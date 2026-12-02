"""Persist package sale/payment branch attribution and post package cash to reception vault.

Revision ID: 0102_package_branch_vault
Revises: 0101_vault_manual_funding
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0102_package_branch_vault"
down_revision: str | Sequence[str] | None = "0101_vault_manual_funding"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("patient_packages", sa.Column("branch_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_patient_packages_branch",
        "patient_packages",
        "branches",
        ["workspace_id", "branch_id"],
        ["workspace_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "ix_patient_packages_workspace_branch",
        "patient_packages",
        ["workspace_id", "branch_id"],
    )

    op.add_column("payment_transactions", sa.Column("branch_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_payment_transactions_branch",
        "payment_transactions",
        "branches",
        ["workspace_id", "branch_id"],
        ["workspace_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "ix_payment_transactions_workspace_branch_created",
        "payment_transactions",
        ["workspace_id", "branch_id", "created_at"],
    )

    # A linked origin appointment is authoritative evidence of the package's
    # sale branch. Branchless historical/profile packages remain unassigned.
    op.execute(sa.text("""
        UPDATE public.patient_packages pp
        SET branch_id = ap.branch_id
        FROM public.appointments ap
        WHERE ap.workspace_id = pp.workspace_id
          AND ap.id = pp.origin_appointment_id
          AND pp.branch_id IS NULL
    """))

    # Posted historical package cash has an authoritative receiving branch:
    # the reception account that already owns its immutable ledger entry.
    # Do not infer a branch for unposted or legacy-backfill transactions.
    op.execute(sa.text("""
        UPDATE public.payment_transactions p
        SET branch_id = account.branch_id
        FROM public.vault_ledger_entries entry
        JOIN public.vault_accounts account
          ON account.workspace_id = entry.workspace_id
         AND account.id = entry.account_id
        WHERE p.workspace_id = entry.workspace_id
          AND p.id = entry.payment_transaction_id
          AND p.patient_package_id IS NOT NULL
          AND p.payment_method = 'cash'
          AND p.branch_id IS NULL
          AND entry.kind IN ('payment', 'refund')
          AND account.kind = 'reception'
          AND account.branch_id IS NOT NULL
    """))

    op.execute(sa.text("""
        CREATE FUNCTION public.guard_patient_package_branch()
        RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER
        SET search_path = public, pg_catalog AS $$
        BEGIN
          IF OLD.branch_id IS NOT NULL
             AND NEW.branch_id IS DISTINCT FROM OLD.branch_id THEN
            RAISE EXCEPTION 'PATIENT_PACKAGE_SALE_BRANCH_IMMUTABLE';
          END IF;
          RETURN NEW;
        END;
        $$;

        CREATE TRIGGER patient_package_sale_branch_guard
        BEFORE UPDATE OF branch_id ON public.patient_packages
        FOR EACH ROW EXECUTE FUNCTION public.guard_patient_package_branch();

        REVOKE EXECUTE ON FUNCTION public.guard_patient_package_branch()
          FROM PUBLIC, anon, authenticated;
    """))

    op.execute(sa.text("""
        CREATE FUNCTION public.guard_payment_transaction_branch()
        RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER
        SET search_path = public, pg_catalog AS $$
        BEGIN
          IF OLD.branch_id IS NOT NULL
             AND NEW.branch_id IS DISTINCT FROM OLD.branch_id THEN
            RAISE EXCEPTION 'PAYMENT_TRANSACTION_BRANCH_IMMUTABLE';
          END IF;
          RETURN NEW;
        END;
        $$;

        CREATE TRIGGER payment_transaction_branch_guard
        BEFORE UPDATE OF branch_id ON public.payment_transactions
        FOR EACH ROW EXECUTE FUNCTION public.guard_payment_transaction_branch();

        REVOKE EXECUTE ON FUNCTION public.guard_payment_transaction_branch()
          FROM PUBLIC, anon, authenticated;
    """))

    # Migration 0099 intentionally requires explicit appointment allocations
    # for cash. Package receipts are a different commercial fact: the package
    # link identifies the payment purpose, while branch_id identifies the
    # physical branch that received the cash. The helper is called after the
    # existing 0099 posting attempt, and only handles package cash with no
    # appointment allocations. It preserves the original vault-opening
    # timestamp/reconciliation guard and the immutable ledger insert.
    op.execute(sa.text("""
        CREATE FUNCTION public.vault_try_post_package_payment(p_transaction_id uuid)
        RETURNS void
        LANGUAGE plpgsql
        SECURITY INVOKER
        SET search_path TO 'public', 'pg_catalog'
        AS $function$
        DECLARE
          p public.payment_transactions%ROWTYPE;
          acct public.vault_accounts%ROWTYPE;
          package_patient_id uuid;
          allocation_count integer;
          branch_active boolean;
          pending_reason text;
          first_seen_at timestamptz;
        BEGIN
          SELECT * INTO p
          FROM public.payment_transactions
          WHERE id = p_transaction_id;
          IF NOT FOUND THEN RETURN; END IF;

          IF p.transaction_type <> 'payment'
             OR p.patient_package_id IS NULL
             OR p.source = 'legacy_backfill'
             OR p.payment_method <> 'cash'
             OR p.currency <> 'EGP' THEN
            RETURN;
          END IF;

          IF EXISTS (
            SELECT 1 FROM public.vault_ledger_entries
            WHERE workspace_id = p.workspace_id
              AND payment_transaction_id = p.id
          ) THEN
            RETURN;
          END IF;

          SELECT count(*) INTO allocation_count
          FROM public.payment_allocations
          WHERE workspace_id = p.workspace_id
            AND transaction_id = p.id;

          -- Existing appointment allocations remain governed exclusively by
          -- the 0099 allocator. Never bypass an incomplete or invalid split.
          IF allocation_count > 0 THEN RETURN; END IF;

          SELECT pp.patient_id INTO package_patient_id
          FROM public.patient_packages pp
          WHERE pp.workspace_id = p.workspace_id
            AND pp.id = p.patient_package_id;

          IF NOT FOUND OR package_patient_id IS DISTINCT FROM p.patient_id THEN
            pending_reason := 'package_payment_package_mismatch';
          ELSIF p.branch_id IS NULL THEN
            pending_reason := 'package_payment_branch_unassigned';
          ELSE
            SELECT b.is_active INTO branch_active
            FROM public.branches b
            WHERE b.workspace_id = p.workspace_id
              AND b.id = p.branch_id;

            IF NOT FOUND THEN
              pending_reason := 'package_payment_branch_unavailable';
            ELSIF branch_active IS NOT TRUE THEN
              pending_reason := 'package_payment_branch_inactive';
            ELSE
              SELECT * INTO acct
              FROM public.vault_accounts
              WHERE workspace_id = p.workspace_id
                AND kind = 'reception'
                AND branch_id = p.branch_id
                AND currency = p.currency
              FOR UPDATE;

              IF NOT FOUND THEN
                pending_reason := 'reception_not_activated';
              END IF;
            END IF;
          END IF;

          SELECT v.created_at INTO first_seen_at
          FROM public.vault_pending_payments v
          WHERE v.workspace_id = p.workspace_id
            AND v.payment_transaction_id = p.id;

          IF pending_reason IS NOT NULL THEN
            INSERT INTO public.vault_pending_payments
                (id, workspace_id, payment_transaction_id, reason)
            VALUES (gen_random_uuid(), p.workspace_id, p.id, pending_reason)
            ON CONFLICT (workspace_id, payment_transaction_id)
            DO UPDATE SET reason = EXCLUDED.reason;
            RETURN;
          END IF;

          IF acct.id IS NULL THEN RETURN; END IF;

          -- Keep 0099's protection against backdated/pre-activation receipts.
          -- Only a freshly observed staff receipt may tolerate bounded clock skew.
          IF (first_seen_at IS NOT NULL AND first_seen_at < acct.opened_at)
             OR (first_seen_at IS NULL AND p.created_at < acct.opened_at)
             OR (p.created_at < acct.opened_at AND
                (p.source <> 'staff'
                 OR first_seen_at - p.created_at > interval '5 seconds')) THEN
            INSERT INTO public.vault_pending_payments
                (id, workspace_id, payment_transaction_id, reason)
            VALUES (
              gen_random_uuid(),
              p.workspace_id,
              p.id,
              CASE
                WHEN p.created_at < acct.opened_at
                 AND first_seen_at >= acct.opened_at
                 AND (p.source <> 'staff'
                      OR first_seen_at - p.created_at > interval '5 seconds')
                THEN 'backdated_receipt_requires_review'
                ELSE 'payment_predates_vault_activation'
              END
            )
            ON CONFLICT (workspace_id, payment_transaction_id)
            DO UPDATE SET reason = EXCLUDED.reason;
            RETURN;
          END IF;

          INSERT INTO public.vault_ledger_entries
              (id, workspace_id, account_id, kind, amount_minor,
               payment_transaction_id, actor_user_id)
          VALUES
              (gen_random_uuid(), p.workspace_id, acct.id, 'payment',
               p.amount_minor, p.id, p.created_by_user_id)
          ON CONFLICT (workspace_id, payment_transaction_id) DO NOTHING;

          DELETE FROM public.vault_pending_payments
          WHERE workspace_id = p.workspace_id
            AND payment_transaction_id = p.id;
        END;
        $function$;

        REVOKE EXECUTE ON FUNCTION public.vault_try_post_package_payment(uuid)
          FROM PUBLIC, anon, authenticated;
    """))

    # Keep the existing 0099 first-observation and allocation posting behavior,
    # then give unallocated package cash its explicit branch-attribution path.
    op.execute(sa.text("""
        CREATE OR REPLACE FUNCTION public.vault_payment_insert_hook()
        RETURNS trigger
        LANGUAGE plpgsql
        SECURITY INVOKER
        SET search_path = public, pg_catalog
        AS $$
        BEGIN
          IF NEW.source <> 'legacy_backfill'
            AND NEW.payment_method IN ('cash','visa','instapay')
            AND NEW.currency = 'EGP' THEN
            INSERT INTO public.vault_pending_payments
                (id, workspace_id, payment_transaction_id, reason)
            VALUES (gen_random_uuid(), NEW.workspace_id, NEW.id, 'awaiting_posting')
            ON CONFLICT (workspace_id, payment_transaction_id) DO NOTHING;
          END IF;

          PERFORM public.vault_try_post_payment(NEW.id);

          IF NEW.patient_package_id IS NOT NULL THEN
            PERFORM public.vault_try_post_package_payment(NEW.id);
          END IF;

          RETURN NEW;
        END;
        $$;

        REVOKE EXECUTE ON FUNCTION public.vault_payment_insert_hook()
          FROM PUBLIC, anon, authenticated;
    """))

    # The application writer roles are explicit; browser roles must never
    # receive direct access to this internal posting helper.
    op.execute(sa.text("""
        DO $$
        BEGIN
          IF EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = 'tia_vault_ledger_writer') THEN
            EXECUTE 'GRANT SELECT (workspace_id, id, patient_id) ON public.patient_packages TO tia_vault_ledger_writer';
            EXECUTE 'GRANT SELECT (workspace_id, id, is_active) ON public.branches TO tia_vault_ledger_writer';
            EXECUTE 'GRANT EXECUTE ON FUNCTION public.vault_try_post_package_payment(uuid) TO tia_vault_ledger_writer';
          END IF;
          IF EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = 'tia_backend_runtime') THEN
            EXECUTE 'GRANT SELECT (workspace_id, id, patient_id) ON public.patient_packages TO tia_backend_runtime';
            EXECUTE 'GRANT SELECT (workspace_id, id, is_active) ON public.branches TO tia_backend_runtime';
            EXECUTE 'GRANT EXECUTE ON FUNCTION public.vault_try_post_package_payment(uuid) TO tia_backend_runtime';
          END IF;
          IF EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = 'service_role') THEN
            EXECUTE 'GRANT EXECUTE ON FUNCTION public.vault_try_post_package_payment(uuid) TO service_role';
          END IF;
        END
        $$;
    """))


def downgrade() -> None:
    op.execute(sa.text("""
        DO $$
        BEGIN
          IF EXISTS (
            SELECT 1 FROM public.patient_packages WHERE branch_id IS NOT NULL
          ) OR EXISTS (
            SELECT 1 FROM public.payment_transactions WHERE branch_id IS NOT NULL
          ) THEN
            RAISE EXCEPTION
              'Package/payment branch attribution is financial history and prevents downgrade.';
          END IF;
        END
        $$;
    """))

    # Restore the exact 0099 payment insert hook before removing its package extension.
    op.execute(sa.text("""
        CREATE OR REPLACE FUNCTION public.vault_payment_insert_hook()
        RETURNS trigger
        LANGUAGE plpgsql
        SECURITY INVOKER
        SET search_path = public, pg_catalog
        AS $$
        BEGIN
          IF NEW.source <> 'legacy_backfill'
            AND NEW.payment_method IN ('cash','visa','instapay')
            AND NEW.currency = 'EGP' THEN
            INSERT INTO public.vault_pending_payments
                (id, workspace_id, payment_transaction_id, reason)
            VALUES (gen_random_uuid(), NEW.workspace_id, NEW.id, 'awaiting_posting')
            ON CONFLICT (workspace_id, payment_transaction_id) DO NOTHING;
          END IF;
          PERFORM public.vault_try_post_payment(NEW.id);
          RETURN NEW;
        END;
        $$;
    """))

    op.execute(sa.text("""
        DROP TRIGGER IF EXISTS payment_transaction_branch_guard
          ON public.payment_transactions;
        DROP FUNCTION IF EXISTS public.guard_payment_transaction_branch();

        DROP TRIGGER IF EXISTS patient_package_sale_branch_guard
          ON public.patient_packages;
        DROP FUNCTION IF EXISTS public.guard_patient_package_branch();

        DROP FUNCTION IF EXISTS public.vault_try_post_package_payment(uuid);
    """))

    op.drop_index(
        "ix_payment_transactions_workspace_branch_created",
        table_name="payment_transactions",
    )
    op.drop_constraint(
        "fk_payment_transactions_branch",
        "payment_transactions",
        type_="foreignkey",
    )
    op.drop_column("payment_transactions", "branch_id")

    op.drop_index(
        "ix_patient_packages_workspace_branch",
        table_name="patient_packages",
    )
    op.drop_constraint(
        "fk_patient_packages_branch",
        "patient_packages",
        type_="foreignkey",
    )
    op.drop_column("patient_packages", "branch_id")
