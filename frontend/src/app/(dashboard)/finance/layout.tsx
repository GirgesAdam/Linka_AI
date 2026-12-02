import { requireSectionAccess } from "@/lib/tia/require-section-access";
import { FinanceNav } from "./finance-nav";

export default async function SectionAccessLayout({ children }: { children: React.ReactNode }) {
  const { workspace } = await requireSectionAccess("administration");
  return (
    <div dir="rtl" lang="ar">
      <FinanceNav isAdmin={workspace.role === "admin"} />
      {children}
    </div>
  );
}
