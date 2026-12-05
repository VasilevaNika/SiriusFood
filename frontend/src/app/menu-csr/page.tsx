"use client";

import { useEffect, useState } from "react";
import { MenuGrid } from "@/components/MenuGrid";
import { PUBLIC_API_URL, type MenuItem } from "@/lib/api";

export default function ClientMenuPage() {
  const [items, setItems] = useState<MenuItem[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      try {
        const response = await fetch(`${PUBLIC_API_URL}/menu/items`, {
          cache: "no-store",
          signal: controller.signal,
        });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const menu = await response.json() as MenuItem[];
        if (!controller.signal.aborted) setItems(menu);
      } catch {
        if (!controller.signal.aborted) setFailed(true);
      }
    }
    void load();
    return () => controller.abort();
  }, [attempt]);

  return (
    <main className="page-shell">
      <h1 className="mb-6 text-3xl font-bold">Меню кампуса</h1>
      {items ? <MenuGrid items={items} /> : failed ? (
        <section className="empty-state" role="alert">
          <p>Не удалось загрузить меню.</p>
          <button onClick={() => { setFailed(false); setAttempt(attempt + 1); }}>
            Попробовать снова
          </button>
        </section>
      ) : <p role="status">Загружаем блюда…</p>}
    </main>
  );
}
