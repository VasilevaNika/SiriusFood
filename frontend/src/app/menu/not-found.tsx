import Link from "next/link";

export default function DishNotFound() {
  return (
    <main className="page-shell">
      <section className="empty-state">
        <h1>Блюдо не найдено</h1>
        <Link href="/menu">Вернуться в меню</Link>
      </section>
    </main>
  );
}
