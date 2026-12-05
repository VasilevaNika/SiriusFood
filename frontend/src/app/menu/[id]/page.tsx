import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { DishArtwork } from "@/components/DishArtwork";
import { AddToCartButton } from "@/components/AddToCartButton";
import { formatPrice, getMenuItem } from "@/lib/api";
import { presentDish } from "@/lib/presentation";

type Props = { params: Promise<{ id: string }> };

export const revalidate = 60;

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const item = await getMenuItem((await params).id);
  if (!item) notFound();

  const title = item.name;
  const description = `${title} в меню кампуса. Цена ${formatPrice(item.price)}.`;
  const url = `/menu/${item.id}`;
  return { title, description, alternates: { canonical: url }, openGraph: { title, description, url } };
}

export default async function MenuItemPage({ params }: Props) {
  const item = await getMenuItem((await params).id);
  if (!item) notFound();
  const artwork = presentDish(item);
  const available = item.is_available !== false;

  return (
    <main className="page-shell detail-page">
      <nav className="breadcrumbs" aria-label="Навигация">
        <Link href="/menu">← Вернуться в меню</Link>
      </nav>
      <article className="grid gap-6 md:grid-cols-2">
        <DishArtwork emoji={artwork.emoji} tone={artwork.tone} category={item.category ?? "Меню"} />
        <div>
          <h1 className="text-4xl font-bold">{item.name}</h1>
          <p className="my-4 text-2xl font-bold">{formatPrice(item.price)}</p>
          <p className="mb-4">{available ? "В наличии" : "Сегодня недоступно"}</p>
          <AddToCartButton available={available} />
        </div>
      </article>
    </main>
  );
}
