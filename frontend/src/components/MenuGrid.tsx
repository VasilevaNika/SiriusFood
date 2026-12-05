import { DishCard } from "@/components/DishCard";
import type { MenuItem } from "@/lib/api";

export function MenuGrid({ items }: { items: MenuItem[] }) {
  return items.length ? (
    <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3" data-menu-grid>
      {items.map((item) => <DishCard key={item.id} item={item} />)}
    </div>
  ) : (
    <p className="empty-state">Меню пока пусто.</p>
  );
}
