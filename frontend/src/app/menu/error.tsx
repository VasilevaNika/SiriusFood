"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { startTransition } from "react";

export default function MenuError({ reset }: { reset: () => void }) {
  const router = useRouter();

  function retry() {
    startTransition(() => {
      router.refresh();
      reset();
    });
  }

  return (
    <main className="page-shell">
      <section className="empty-state" role="alert">
        <h1>Меню временно недоступно</h1>
        <p>Не удалось связаться с сервисом меню. Попробуйте ещё раз.</p>
        <button className="rounded-lg bg-orange-700 px-4 py-2 text-white" onClick={retry}>
          Попробовать снова
        </button>
        <Link href="/">На главную</Link>
      </section>
    </main>
  );
}
