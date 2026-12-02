import { PageHeader } from "@/components/page-header";
import { tiaRequest } from "@/lib/tia/api";
import type { ReceptionVault, VaultPendingPayment } from "@/lib/vault";

import { requireFinanceAdmin } from "../finance-access";
import { PendingVaultPayments } from "../pending-vault-payments";

export default async function ReviewsPage() {
  const { workspace, me } = await requireFinanceAdmin();
  const [pendingResult, receptionResult] = await Promise.allSettled([
    tiaRequest<VaultPendingPayment[]>("/vault/pending-payments"),
    tiaRequest<ReceptionVault[]>("/vault/reception"),
  ]);
  const scope = workspace.workspace_id + ":" + me.user.id;

  return (
    <>
      <PageHeader title="المراجعات المالية" description="راجع أدلة إسناد الحركات المعلقة قبل اعتماد أي ترحيل." />
      {receptionResult.status === "rejected" && (
        <p role="alert" className="mb-4 rounded-xl bg-amber-50 p-4 text-sm text-amber-900">
          تعذر التحقق من حالة خزائن الاستقبال. أعد تحميل الصفحة لإتاحة ترحيل الدفعات النقدية المؤهلة.
        </p>
      )}
      <PendingVaultPayments key={scope} scope={scope} isDemo={workspace.is_demo === true}
        payments={pendingResult.status === "fulfilled" ? pendingResult.value : []}
        vaults={receptionResult.status === "fulfilled" ? receptionResult.value : []}
        unavailable={pendingResult.status === "rejected"} />
    </>
  );
}
