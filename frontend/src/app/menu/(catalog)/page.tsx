import type { Metadata } from "next";
import { MenuGrid } from "@/components/MenuGrid";
import { getMenuItems } from "@/lib/api";

export const revalidate = 60;

export const metadata: Metadata = {
  title: "Меню кампуса",
  description: "Блюда кампуса «Сириус.Еда»: актуальные цены и наличие.",
  alternates: { canonical: "/menu" },
  openGraph: {
    title: "Меню кампуса · Сириус.Еда",
    description: "Посмотрите блюда, цены и наличие перед обедом.",
    url: "/menu",
  },
};

export default async function MenuPage() {
  const items = await getMenuItems();
  return (
    <main id="menu" className="page-shell">
      <h1 className="mb-6 text-3xl font-bold">Меню кампуса</h1>
      <MenuGrid items={items} />
    </main>
  );
}
