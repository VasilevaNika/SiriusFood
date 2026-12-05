"""Генерация PDF-чека заказа."""
import time
from pathlib import Path

from app.core.config import settings
from app.entities import Order, User

RECEIPTS_DIR = Path(__file__).resolve().parent.parent.parent / "receipts"


def _minimal_pdf(lines: list[str]) -> bytes:
    """Одностраничный PDF без сторонних библиотек (только латиница и цифры)."""
    text = "BT /F1 14 Tf 60 780 Td 20 TL " + " ".join(f"({line}) '" for line in lines) + " ET"
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
        "/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(text)} >>\nstream\n{text}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = "%PDF-1.4\n", []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n{body}\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n"
    out += "".join(f"{offset:010d} 00000 n \n" for offset in offsets)
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    return out.encode("ascii")


def generate_receipt_pdf(order: Order, customer: User) -> Path:
    """Создаёт receipts/order_<id>.pdf и возвращает путь. Долго (~2 с)."""
    time.sleep(settings.FAKE_PDF_SECONDS)  # имитация тяжёлой вёрстки PDF
    RECEIPTS_DIR.mkdir(exist_ok=True)
    path = RECEIPTS_DIR / f"order_{order.id}.pdf"
    path.write_bytes(_minimal_pdf([
        "Sirius.Food - receipt",
        f"Order #{order.id}",
        f"Customer id: {customer.id}",
        f"Item id: {order.item_id} x {order.quantity}",
        f"Total: {order.amount:.2f} RUB",
    ]))
    return path
