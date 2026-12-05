"""
Генерация Python-кода из контракта proto/delivery.proto (ЛР № 6).

    python -m scripts.gen_proto            # перегенерировать delivery_contract/
    python -m scripts.gen_proto --out DIR  # сгенерировать в другую папку (так делает тест)

Почему не просто `protoc -Iproto --python_out=.`, как в методичке: тогда файлы
delivery_pb2.py / delivery_pb2_grpc.py лягут в корень проекта, а второй из них
импортирует первый как `import delivery_pb2` — это работает, только если корень
проекта в sys.path. Здесь каталог proto «монтируется» под именем пакета
(-Idelivery_contract=proto), и protoc сам пишет корректный импорт
`from delivery_contract import delivery_pb2`. Сгенерированный код лежит в
отдельном пакете и не смешивается с рукописным.

Создаются:
    delivery_pb2.py       — классы сообщений (AssignCourierRequest, Delivery, ...);
    delivery_pb2.pyi      — подсказки типов для IDE;
    delivery_pb2_grpc.py  — DeliveryServiceStub (клиент) и DeliveryServiceServicer (сервер).
Руками эти файлы не правят: правят .proto и запускают генерацию заново.
"""
import argparse
import sys
from importlib import resources
from pathlib import Path

from grpc_tools import protoc

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = "delivery_contract"
PROTO = ROOT / "proto" / "delivery.proto"


def generate(out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / PACKAGE).mkdir(exist_ok=True)
    init = out_dir / PACKAGE / "__init__.py"
    if not init.exists():
        init.write_text('"""Код, сгенерированный из proto/delivery.proto. Не редактировать вручную."""\n',
                        encoding="utf-8")
    # Стандартные типы (google/protobuf/timestamp.proto) поставляются вместе с grpcio-tools.
    well_known = resources.files("grpc_tools") / "_proto"
    code = protoc.main([
        "grpc_tools.protoc",
        f"-I{PACKAGE}={PROTO.parent}",
        f"-I{well_known}",
        f"--python_out={out_dir}",
        f"--pyi_out={out_dir}",
        f"--grpc_python_out={out_dir}",
        str(PROTO),
    ])
    if code != 0:
        sys.exit(f"protoc завершился с кодом {code}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT)
    args = parser.parse_args()
    generate(args.out)
    print(f"Сгенерировано в {args.out / PACKAGE}")


if __name__ == "__main__":
    main()
