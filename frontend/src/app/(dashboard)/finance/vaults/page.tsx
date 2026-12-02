import Link from "next/link";

import { PageHeader } from "@/components/page-header";
import { formatMoney } from "@/lib/format";
import { tiaRequest } from "@/lib/tia/api";
import type { MainTreasury, ReceptionVault } from "@/lib/vault";

import { ReceptionVaultSection } from "../../dashboard/reception-vault-section";
import { requireFinanceAdmin } from "../finance-access";
import { MainTreasurySection } from "../main-treasury-section";

const views = [
  { id: "reception", label: "خزائن الاستقبال" },
  { id: "treasury", label: "الخزنة الرئيسية" },
];

export default async function VaultsPage({ searchParams }: { searchParams: Promise<{ view?: string; branch?: string }> }) {
  const { workspace, me } = await requireFinanceAdmin();
  const params = await searchParams;
  const view = params.view === "treasury" ? "treasury" : "reception";
  const [treasuryResult, receptionResult] = await Promise.allSettled([
    tiaRequest<MainTreasury>("/vault/treasury"),
    tiaRequest<ReceptionVault[]>("/vault/reception"),
  ]);
  const vaults = receptionResult.status === "fulfilled" ? receptionResult.value : [];
  const selectedVault = vaults.find((vault) => vault.branch_id === params.branch) ?? vaults[0];
  const scope = workspace.workspace_id + ":" + me.user.id;

  return (
    <>
      <PageHeader title="الخزائن" description="تابع الأرصدة المسجلة وحركات خزائن الاستقبال والخزنة الرئيسية." />
      <nav aria-label="عرض الخزائن" className="mb-5 flex gap-4 border-b border-[var(--border)]">
        {views.map(({ id, label }) => (
          <Link key={id} href={`/finance/vaults?view=${id}`} aria-current={id === view ? "page" : undefined}
            className="border-b-2 border-transparent px-2 py-2.5 text-sm font-bold text-[var(--muted-strong)] hover:text-[var(--accent-strong)] aria-[current=page]:border-[var(--accent-strong)] aria-[current=page]:text-[var(--accent-strong)]">
            {label}
          </Link>
        ))}
      </nav>
      {view === "reception" ? (
        <>
          <p className="mb-3 text-sm text-[var(--muted-strong)]">تُفعّل خزائن الاستقبال تلقائيًا للفروع النشطة.</p>
          {!workspace.is_demo && vaults.length > 1 && (
            <nav aria-label="خزائن الفروع" className="mb-4 flex flex-wrap gap-2">
              {vaults.map((vault) => (
                <Link key={vault.branch_id} href={`/finance/vaults?${new URLSearchParams({ view: "reception", branch: vault.branch_id })}`}
                  aria-current={vault.branch_id === selectedVault?.branch_id ? "page" : undefined}
                  className="inline-flex items-center gap-3 rounded-xl border border-[var(--border)] px-3 py-2 text-sm hover:bg-[var(--surface-2)] aria-[current=page]:border-[var(--accent-strong)] aria-[current=page]:bg-[var(--surface-2)]">
                  <span className="font-bold">{vault.branch_name}</span>
                  <span className="tabular-nums text-[var(--muted-strong)]">
                    {vault.activated ? formatMoney(vault.balance_minor, vault.currency) : "غير متاحة"}
                  </span>
                </Link>
              ))}
            </nav>
          )}
          <ReceptionVaultSection key={scope} scope={scope} vaults={selectedVault ? [selectedVault] : []}
            unavailable={receptionResult.status === "rejected"} isDemo={workspace.is_demo === true} />
        </>
      ) : treasuryResult.status === "fulfilled" ? (
        <MainTreasurySection key={scope} scope={scope} treasury={treasuryResult.value}
          vaults={vaults} movements={treasuryResult.value.recent_movements} isDemo={workspace.is_demo === true} />
      ) : (
        <p role="alert" className="rounded-xl bg-amber-50 p-4 text-sm text-amber-900">تعذر تحميل الخزنة الرئيسية. أعد تحميل الصفحة للمحاولة مجددًا.</p>
      )}
    </>
  );
}
