import { redirect } from "next/navigation";
import { requireSectionAccess } from "@/lib/tia/require-section-access";

export async function requireFinanceAdmin() {
  const context = await requireSectionAccess("administration");
  if (context.workspace.role !== "admin") redirect("/forbidden");
  return context;
}
