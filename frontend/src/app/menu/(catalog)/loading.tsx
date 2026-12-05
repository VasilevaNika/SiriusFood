export default function MenuLoading() {
  return (
    <main className="page-shell" aria-busy="true">
      <p role="status">Загружаем блюда…</p>
      <div className="mt-5 grid gap-4 sm:grid-cols-2 lg:grid-cols-3" aria-hidden="true">
        {Array.from({ length: 6 }, (_, index) =>
          <div key={index} className="h-44 animate-pulse rounded-2xl bg-orange-100" />
        )}
      </div>
    </main>
  );
}
