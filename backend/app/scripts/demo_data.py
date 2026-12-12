"""一键重建演示库：清空全部数据 → 重建 RBAC 种子 → 生成近一个月的进销存演示数据。

用法（在 backend/ 下执行）：

    uv run python -m app.scripts.demo_data --yes

步骤：
1. TRUNCATE 所有业务/系统表（外键检查临时关闭），自增主键回到 1，alembic_version 不动；
2. 复用 `app.scripts.seed.run_seed`：写入菜单/按钮种子、admin 超级管理员、默认仓库；
3. 生成基础资料（分类、商品、规格、供应商、客户、仓库）与近 N 天（默认 30 天）的
   采购、销售、退货、盘点数据，其中今天的单据也包含在内。

库存一律经 `services.stock.adjust_stock` 变更并写流水，保证「单据审核 + 库存表 + 流水表」
三者在同一份数据里自洽；单据号按业务日期生成（CG 采购 / CT 采购退货 / XS 销售 /
XT 销售退货 / PD 盘点），不依赖当天日期。
"""

import argparse
import asyncio
import logging
import random
import sys
from time import perf_counter
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

import app.models  # noqa: F401  确保所有表都注册到 Base.metadata
from app.core.config import get_settings
from app.core.db import Base, SessionLocal, engine
from app.models import (
    Category,
    Customer,
    Product,
    PurchaseOrder,
    PurchaseOrderItem,
    PurchaseReturn,
    PurchaseReturnItem,
    SalesOrder,
    SalesOrderItem,
    SalesReturn,
    SalesReturnItem,
    Sku,
    StockCheck,
    StockCheckItem,
    StockLog,
    Supplier,
    User,
    Warehouse,
)
from app.scripts.seed import run_seed
from app.services.stock import adjust_stock, default_warehouse_id

RNG = random.Random(20261212)

PURCHASE_IN_BIZ = "采购入库"
PURCHASE_RETURN_BIZ = "采购退货"
SALES_OUT_BIZ = "销售出库"
SALES_RETURN_BIZ = "销售退货"
GAIN_BIZ = "盘盈"
LOSS_BIZ = "盘亏"
INITIAL_BIZ = "期初建账"

CATEGORY_TREE: dict[str, list[str]] = {
    "主粮": ["犬粮", "猫粮"],
    "零食": ["犬零食", "猫零食", "洁齿骨"],
    "玩具": ["毛绒玩具", "互动玩具", "啃咬玩具"],
    "清洁护理": ["香波浴液", "除臭清洁", "美容工具"],
    "日用百货": ["猫砂", "食盆水碗", "窝垫"],
    "医疗保健": ["营养保健", "驱虫护理"],
}

BRANDS = [
    "皇家", "冠能", "麦富迪", "顽皮", "比瑞吉", "伯纳天纯",
    "卫仕", "疯狂小狗", "小佩", "霍曼", "麦德氏", "耐威克",
]

PRODUCT_NAMES: dict[str, list[str]] = {
    "犬粮": ["经典成犬粮", "幼犬奶糕粮", "无谷鲜肉犬粮", "冻干双拼犬粮", "小型犬专用粮", "老年犬养护粮"],
    "猫粮": ["全价成猫粮", "幼猫奶糕粮", "无谷冻干猫粮", "室内猫专用粮", "鲜肉发酵猫粮", "绝育猫体重管理粮"],
    "犬零食": ["鸡肉干", "牛肉粒", "磨牙棒", "冻干鸡胸肉", "鸭肉薯条", "奶酪小方"],
    "猫零食": ["猫条", "冻干鹌鹑", "蒸煮鸡胸肉", "鱼肉粒", "猫薄荷饼干", "化毛膏零食"],
    "洁齿骨": ["洁齿咬胶", "除口臭骨棒", "薄荷洁齿条", "牛皮咬骨", "洁齿磨牙圈", "清新口气骨"],
    "毛绒玩具": ["发声毛绒球", "耐咬毛绒狐狸", "逗猫棒套装", "毛绒胡萝卜", "发声小黄鸭", "毛绒鱼抱枕"],
    "互动玩具": ["激光逗猫笔", "自动滚球", "漏食球", "飞盘", "拔河绳", "弹力球"],
    "啃咬玩具": ["天然橡胶咬胶", "耐咬尼龙骨", "漏食咬胶", "TPR 咬球", "玉米淀粉咬棒", "绳结咬胶"],
    "香波浴液": ["除菌香波", "柔顺亮毛香波", "幼宠专用香波", "猫咪免洗香波", "驱虫香波", "低敏舒缓香波"],
    "除臭清洁": ["宠物除臭喷雾", "地板清洁剂", "猫砂除臭粉", "耳部清洁液", "眼部清洁液", "环境消毒液"],
    "美容工具": ["针梳", "开结梳", "宠物指甲剪", "电推剪", "吸水毛巾", "美容围裙"],
    "猫砂": ["膨润土猫砂", "豆腐猫砂", "混合猫砂", "除臭水晶砂", "活性炭猫砂", "松木猫砂"],
    "食盆水碗": ["陶瓷食盆", "不锈钢双碗", "自动饮水机", "慢食碗", "便携水壶", "防滑餐垫"],
    "窝垫": ["四季通用窝", "凉感冰丝垫", "加厚保暖垫", "猫爬架吊床", "可拆洗狗窝", "航空箱垫"],
    "营养保健": ["复合维生素片", "关节软骨素", "益生菌粉", "卵磷脂颗粒", "钙片", "化毛膏"],
    "驱虫护理": ["体内驱虫片", "体外驱虫滴剂", "驱虫项圈", "耳螨滴剂", "皮肤护理喷剂", "宠物碘伏"],
}

# 叶子分类 -> (销售单位, 规格列表, 采购箱规候选, 进价区间)
LEAF_PROFILE: dict[str, tuple[str, list[str], list[int], tuple[float, float]]] = {
    "犬粮": ("袋", ["1.5kg", "5kg", "10kg"], [4, 6], (60, 260)),
    "猫粮": ("袋", ["1kg", "2kg", "5kg"], [6, 8], (50, 240)),
    "犬零食": ("袋", ["100g", "300g", "500g"], [12, 24], (15, 60)),
    "猫零食": ("袋", ["40g", "100g", "200g"], [12, 24], (10, 45)),
    "洁齿骨": ("袋", ["3支装", "7支装", "14支装"], [12, 24], (12, 50)),
    "毛绒玩具": ("个", ["小号", "中号", "大号"], [12, 24], (12, 45)),
    "互动玩具": ("个", ["小号", "中号", "大号"], [12, 24], (10, 60)),
    "啃咬玩具": ("个", ["S码", "M码", "L码"], [12, 24], (8, 40)),
    "香波浴液": ("瓶", ["250ml", "500ml", "1L"], [12, 24], (18, 70)),
    "除臭清洁": ("瓶", ["300ml", "500ml", "750ml"], [12, 24], (12, 55)),
    "美容工具": ("个", ["标准款", "加大款", "专业款"], [12, 24], (15, 120)),
    "猫砂": ("袋", ["5L", "10L", "20L"], [6, 12], (18, 60)),
    "食盆水碗": ("个", ["小号", "中号", "大号"], [12, 24], (10, 80)),
    "窝垫": ("个", ["S码", "M码", "L码"], [6, 12], (40, 160)),
    "营养保健": ("瓶", ["30粒", "60粒", "120粒"], [12, 24], (20, 90)),
    "驱虫护理": ("瓶", ["单支装", "3支装", "6支装"], [12, 24], (25, 110)),
}

SUPPLIER_CITIES = ["上海", "北京", "广州", "深圳", "杭州", "成都", "南京", "苏州", "武汉", "西安", "青岛", "天津"]
CONTACTS = ["张伟", "李娜", "王强", "刘洋", "陈静", "杨帆", "赵磊", "孙悦", "周敏", "吴刚", "郑爽", "冯涛"]
STORE_PREFIX = ["萌宠", "毛孩子", "爱宠", "宠爱", "阿猫阿狗", "小爪", "豆豆", "旺旺", "喵星", "宠物星球", "暖宠", "贝贝", "快乐", "优宠", "星宠"]
STORE_KIND = ["宠物店", "宠物生活馆", "宠物医院", "宠物用品店"]
SURNAMES = ["王", "李", "张", "刘", "陈", "杨", "赵", "黄", "周", "吴", "徐", "孙"]
PAY_METHODS = ["cash", "wechat", "alipay", "bank"]
PAY_WEIGHTS = [35, 40, 20, 5]
PURCHASE_REMARKS = [None, None, "补货", "常规采购", "活动备货"]
SALES_REMARKS = [None, None, None, "会员日优惠", "门店零售", "线上订单"]


@dataclass
class SkuMeta:
    product_name: str
    spec: str
    purchase_unit: str
    ratio: Decimal
    purchase_price: Decimal
    retail_price: Decimal
    weight: int


class _DocNo:
    """按业务日期生成单号：前缀 + yyyyMMdd + 4 位当日流水。"""

    def __init__(self) -> None:
        self._counters: dict[str, int] = {}

    def next(self, prefix: str, day: date) -> str:
        key = f"{prefix}{day:%Y%m%d}"
        n = self._counters.get(key, 0) + 1
        self._counters[key] = n
        return f"{key}{n:04d}"


def _q(value: float | Decimal) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _rand(low: float, high: float) -> Decimal:
    """随机比例因子的 Decimal 版本，避免 Decimal 与 float 混算。"""
    return Decimal(str(RNG.uniform(low, high)))


def _ts(day: date) -> datetime:
    """业务日期对应的 UTC 时间戳（1~9 点 UTC ≈ 9~17 点北京时间）。"""
    return datetime.combine(
        day, time(hour=RNG.randint(1, 9), minute=RNG.randint(0, 59), second=RNG.randint(0, 59))
    )


def _audit_time(created: datetime) -> datetime:
    return created + timedelta(minutes=RNG.randint(3, 90))


def _phone() -> str:
    return f"1{RNG.choice([3, 5, 7, 8, 9])}{RNG.randint(10**8, 10**9 - 1)}"


class _Progress:
    """轻量进度条：TTY 下原地刷新；重定向到文件或 CI 时按 10% 节流逐行输出。"""

    _WIDTH = 24

    def __init__(self, label: str, total: int) -> None:
        self.label = label
        self.total = max(int(total), 1)
        self.done = 0
        self._suffix = ""
        self._tty = sys.stdout.isatty()
        self._bucket = -1
        if self._tty:
            self._draw()

    def update(self, step: int = 1, suffix: str | None = None) -> None:
        if suffix is not None:
            self._suffix = suffix
        self.done = min(self.done + step, self.total)
        if self._tty:
            self._draw()
            return
        bucket = self.done * 10 // self.total
        if bucket != self._bucket:
            self._bucket = bucket
            print(f"{self.label}：{self.done}/{self.total}", flush=True)

    def _draw(self) -> None:
        ratio = self.done / self.total
        filled = int(self._WIDTH * ratio)
        bar = "█" * filled + "░" * (self._WIDTH - filled)
        line = f"{self.label} [{bar}] {self.done}/{self.total} {ratio:>6.1%}"
        if self._suffix:
            line += f"  {self._suffix}"
        sys.stdout.write("\r\033[K" + line)
        sys.stdout.flush()

    def close(self) -> None:
        if self._tty:
            self._draw()
            sys.stdout.write("\n")
        elif self._bucket < 10:
            print(f"{self.label}：{self.done}/{self.total}", flush=True)
        sys.stdout.flush()


async def truncate_all() -> None:
    """清空 Base.metadata 里的全部表并重置自增；alembic_version 不在 metadata 中，保持不动。"""
    async with engine.begin() as conn:
        await conn.execute(text("SET FOREIGN_KEY_CHECKS=0"))
        for table in Base.metadata.sorted_tables:
            await conn.execute(text(f"TRUNCATE TABLE `{table.name}`"))
        await conn.execute(text("SET FOREIGN_KEY_CHECKS=1"))


async def _stamp_logs(db: AsyncSession, biz_no: str, ts: datetime) -> None:
    """把本次单据产生的流水时间对齐到业务时间（created_at 默认取当前时间）。"""
    await db.execute(
        update(StockLog).where(StockLog.biz_no == biz_no).values(created_at=ts, updated_at=ts)
    )


async def _seed_base(
    db: AsyncSession,
) -> tuple[list[Sku], dict[int, SkuMeta], list[Supplier], list[Customer], int]:
    leaf_ids: dict[str, int] = {}
    for top_sort, (top_name, leaves) in enumerate(CATEGORY_TREE.items(), start=1):
        top = Category(name=top_name, parent_id=0, sort=top_sort, status=1)
        db.add(top)
        await db.flush()
        for leaf_sort, leaf_name in enumerate(leaves, start=1):
            leaf = Category(name=leaf_name, parent_id=top.id, sort=leaf_sort, status=1)
            db.add(leaf)
            await db.flush()
            leaf_ids[leaf_name] = leaf.id

    skus: list[Sku] = []
    meta: dict[int, SkuMeta] = {}
    product_index = 0
    progress = _Progress("生成基础资料", sum(len(names) for names in PRODUCT_NAMES.values()))
    for leaf_name, names in PRODUCT_NAMES.items():
        unit, specs, ratios, price_range = LEAF_PROFILE[leaf_name]
        purchase_unit = "箱" if unit in ("袋", "瓶") else "盒"
        for base_name in names:
            product_index += 1
            brand = RNG.choice(BRANDS)
            product = Product(
                code=f"P{product_index:04d}",
                name=f"{brand}{base_name}",
                category_id=leaf_ids[leaf_name],
                brand=brand,
                unit=unit,
                status=1,
            )
            db.add(product)
            await db.flush()
            base_price = RNG.uniform(*price_range)
            for k in range(RNG.randint(2, 3)):
                purchase_price = _q(base_price * (0.6, 1.0, 1.6)[k])
                retail_price = _q(purchase_price * _rand(1.35, 1.9))
                sku = Sku(
                    product_id=product.id,
                    code=f"{product.code}-{k + 1:02d}",
                    spec=specs[k],
                    barcode=f"69{RNG.randint(10**9, 10**10 - 1)}{RNG.randint(0, 9)}",
                    purchase_unit=purchase_unit,
                    purchase_ratio=Decimal(RNG.choice(ratios)),
                    purchase_price=purchase_price,
                    retail_price=retail_price,
                    stock_lower=Decimal(RNG.choice(ratios)) * 2,
                    status=1,
                )
                db.add(sku)
                await db.flush()
                skus.append(sku)
                meta[sku.id] = SkuMeta(
                    product_name=product.name,
                    spec=sku.spec,
                    purchase_unit=purchase_unit,
                    ratio=sku.purchase_ratio,
                    purchase_price=purchase_price,
                    retail_price=retail_price,
                    weight=4 if leaf_name in ("犬粮", "猫粮", "猫砂") else 1,
                )
            progress.update(suffix=f"{product.code} {product.name}")
    progress.close()

    suppliers: list[Supplier] = []
    for city in SUPPLIER_CITIES:
        for kind in ("宠物用品", "宠物食品"):
            supplier = Supplier(
                name=f"{city}{kind}贸易有限公司",
                contact=RNG.choice(CONTACTS),
                phone=_phone(),
                address=f"{city}市宠物产业园{RNG.randint(1, 20)}号楼",
                status=1,
            )
            db.add(supplier)
            suppliers.append(supplier)

    customers: list[Customer] = []
    used_names: set[str] = set()
    while len(customers) < 30:
        name = f"{RNG.choice(STORE_PREFIX)}{RNG.choice(STORE_KIND)}"
        if name in used_names:
            continue
        used_names.add(name)
        customers.append(Customer(name=name, phone=_phone(), status=1))
    for _ in range(20):
        customers.append(
            Customer(name=f"{RNG.choice(SURNAMES)}{RNG.choice(('先生', '女士'))}", phone=_phone(), status=1)
        )
    for customer in customers:
        db.add(customer)

    # 第二个仓库只用于基础资料展示，业务单据仍走默认仓库（取 id 最小的启用仓库）
    db.add(Warehouse(name="华东分仓", code="EAST", is_default=0, status=1))

    await db.commit()
    return skus, meta, suppliers, customers, await default_warehouse_id(db)


async def _seed_opening_stock(
    db: AsyncSession,
    warehouse_id: int,
    admin_id: int,
    skus: list[Sku],
    meta: dict[int, SkuMeta],
    start_day: date,
    no_gen: _DocNo,
) -> dict[int, Decimal]:
    ts = _ts(start_day)
    check = StockCheck(
        check_no=no_gen.next("PD", start_day),
        warehouse_id=warehouse_id,
        check_type=1,
        check_date=start_day,
        status=1,
        remark="期初建账",
        created_by=admin_id,
        created_at=ts,
        updated_at=ts,
        audited_at=_audit_time(ts),
        audited_by=admin_id,
    )
    db.add(check)
    await db.flush()

    qty_map: dict[int, Decimal] = {}
    progress = _Progress("期初建账", len(skus))
    for sku in skus:
        info = meta[sku.id]
        opening = Decimal(RNG.randint(40, 400))
        db.add(
            StockCheckItem(
                check_id=check.id,
                sku_id=sku.id,
                sku_name=info.product_name,
                spec=info.spec,
                book_qty=Decimal("0"),
                actual_qty=opening,
                diff_qty=opening,
            )
        )
        qty_map[sku.id] = opening
        await adjust_stock(
            db,
            warehouse_id=warehouse_id,
            sku_id=sku.id,
            change_qty=opening,
            biz_type=INITIAL_BIZ,
            biz_no=check.check_no,
            biz_date=start_day,
            created_by=admin_id,
        )
        progress.update(suffix=f"{info.product_name} {info.spec}")
    progress.close()
    await _stamp_logs(db, check.check_no, ts)
    await db.commit()
    return qty_map


async def generate(db: AsyncSession, admin_id: int, days: int) -> None:
    today = date.today()
    start_day = today - timedelta(days=days)
    no_gen = _DocNo()

    skus, meta, suppliers, customers, warehouse_id = await _seed_base(db)
    qty_map = await _seed_opening_stock(
        db, warehouse_id, admin_id, skus, meta, start_day, no_gen
    )

    audited_purchases: list[dict[str, Any]] = []
    audited_sales: list[dict[str, Any]] = []

    async def create_purchase(day: date) -> bool:
        chosen = RNG.sample(skus, RNG.randint(2, 5))
        lines: list[dict[str, Any]] = []
        total = Decimal("0")
        for sku in chosen:
            info = meta[sku.id]
            qty = Decimal(RNG.randint(1, 12))
            unit_price = _q(info.purchase_price * _rand(0.95, 1.05))
            amount = _q(qty * unit_price)
            total += amount
            lines.append(
                {
                    "sku_id": sku.id,
                    "sku_name": info.product_name,
                    "spec": info.spec,
                    "qty": qty,
                    "unit": info.purchase_unit,
                    "ratio": info.ratio,
                    "base_qty": qty * info.ratio,
                    "unit_price": unit_price,
                    "amount": amount,
                }
            )

        ts = _ts(day)
        audited = RNG.random() >= 0.1
        order = PurchaseOrder(
            order_no=no_gen.next("CG", day),
            supplier_id=RNG.choice(suppliers).id,
            warehouse_id=warehouse_id,
            order_date=day,
            status=1 if audited else 0,
            total_amount=total,
            remark=RNG.choice(PURCHASE_REMARKS),
            created_by=admin_id,
            created_at=ts,
            updated_at=ts,
            audited_at=_audit_time(ts) if audited else None,
            audited_by=admin_id if audited else None,
        )
        db.add(order)
        await db.flush()
        items: list[PurchaseOrderItem] = []
        for line in lines:
            item = PurchaseOrderItem(order_id=order.id, returned_base_qty=Decimal("0"), **line)
            db.add(item)
            items.append(item)
        await db.flush()

        if not audited:
            return True
        for item in items:
            await adjust_stock(
                db,
                warehouse_id=warehouse_id,
                sku_id=item.sku_id,
                change_qty=item.base_qty,
                biz_type=PURCHASE_IN_BIZ,
                biz_no=order.order_no,
                biz_date=day,
                amount=item.amount,
                created_by=admin_id,
            )
            qty_map[item.sku_id] = qty_map.get(item.sku_id, Decimal("0")) + item.base_qty
        await _stamp_logs(db, order.order_no, ts)
        audited_purchases.append(
            {
                "order_id": order.id,
                "supplier_id": order.supplier_id,
                "items": items,
            }
        )
        return True

    async def create_sale(day: date) -> bool:
        available = [sku for sku in skus if qty_map.get(sku.id, Decimal("0")) >= 1]
        if not available:
            return False
        weights = [meta[sku.id].weight for sku in available]
        picks: list[Sku] = []
        for _ in range(RNG.randint(1, 5)):
            sku = RNG.choices(available, weights=weights, k=1)[0]
            if sku not in picks:
                picks.append(sku)

        lines: list[dict[str, Any]] = []
        total = Decimal("0")
        for sku in picks:
            info = meta[sku.id]
            qty = Decimal(min(RNG.randint(1, 6), int(qty_map[sku.id])))
            unit_price = _q(info.retail_price * _rand(0.9, 1.1))
            amount = _q(qty * unit_price)
            total += amount
            lines.append(
                {
                    "sku_id": sku.id,
                    "sku_name": info.product_name,
                    "spec": info.spec,
                    "qty": qty,
                    "unit_price": unit_price,
                    "amount": amount,
                }
            )

        discount = _q(total * _rand(0.01, 0.04)) if RNG.random() < 0.25 else Decimal("0.00")
        payable = total - discount
        paid = _q(payable - _rand(1, 15)) if RNG.random() < 0.08 else payable
        paid = max(Decimal("0.00"), paid)
        customer = RNG.choice(customers) if RNG.random() < 0.8 else None
        ts = _ts(day)
        audited = RNG.random() >= 0.08
        order = SalesOrder(
            order_no=no_gen.next("XS", day),
            customer_id=customer.id if customer else None,
            customer_name=customer.name if customer else None,
            warehouse_id=warehouse_id,
            sales_date=day,
            status=1 if audited else 0,
            total_amount=total,
            discount_amount=discount,
            payable_amount=payable,
            paid_amount=paid,
            pay_method=RNG.choices(PAY_METHODS, weights=PAY_WEIGHTS, k=1)[0],
            remark=RNG.choice(SALES_REMARKS),
            created_by=admin_id,
            created_at=ts,
            updated_at=ts,
            audited_at=_audit_time(ts) if audited else None,
            audited_by=admin_id if audited else None,
        )
        db.add(order)
        await db.flush()
        items: list[SalesOrderItem] = []
        for line in lines:
            item = SalesOrderItem(order_id=order.id, returned_qty=Decimal("0"), **line)
            db.add(item)
            items.append(item)
        await db.flush()

        if not audited:
            return True
        for item in items:
            await adjust_stock(
                db,
                warehouse_id=warehouse_id,
                sku_id=item.sku_id,
                change_qty=-item.qty,
                biz_type=SALES_OUT_BIZ,
                biz_no=order.order_no,
                biz_date=day,
                amount=item.amount,
                created_by=admin_id,
            )
            qty_map[item.sku_id] = qty_map.get(item.sku_id, Decimal("0")) - item.qty
        await _stamp_logs(db, order.order_no, ts)
        audited_sales.append(
            {
                "order_id": order.id,
                "customer_id": order.customer_id,
                "customer_name": order.customer_name,
                "items": items,
            }
        )
        return True

    async def create_purchase_return(day: date) -> bool:
        if not audited_purchases:
            return False
        target = RNG.choice(audited_purchases[-40:])
        candidates = [
            item
            for item in target["items"]
            if item.base_qty - item.returned_base_qty >= item.ratio
        ]
        if not candidates:
            return False

        lines: list[dict[str, Any]] = []
        total = Decimal("0")
        for item in RNG.sample(candidates, min(len(candidates), RNG.randint(1, 2))):
            remaining = item.base_qty - item.returned_base_qty
            qty = Decimal(RNG.randint(1, min(3, int(remaining / item.ratio))))
            base_qty = qty * item.ratio
            if qty_map.get(item.sku_id, Decimal("0")) < base_qty:
                continue
            amount = _q(qty * item.unit_price)
            total += amount
            lines.append(
                {
                    "purchase_order_item_id": item.id,
                    "sku_id": item.sku_id,
                    "sku_name": item.sku_name,
                    "spec": item.spec,
                    "qty": qty,
                    "unit": item.unit,
                    "ratio": item.ratio,
                    "base_qty": base_qty,
                    "unit_price": item.unit_price,
                    "amount": amount,
                }
            )
        if not lines:
            return False

        ts = _ts(day)
        order = PurchaseReturn(
            return_no=no_gen.next("CT", day),
            purchase_order_id=target["order_id"],
            supplier_id=target["supplier_id"],
            warehouse_id=warehouse_id,
            return_date=day,
            status=1,
            total_amount=total,
            remark=RNG.choice((None, "质量问题退货", "临期退货")),
            created_by=admin_id,
            created_at=ts,
            updated_at=ts,
            audited_at=_audit_time(ts),
            audited_by=admin_id,
        )
        db.add(order)
        await db.flush()
        for line in lines:
            db.add(PurchaseReturnItem(return_id=order.id, **line))
            original = next(i for i in target["items"] if i.id == line["purchase_order_item_id"])
            original.returned_base_qty = original.returned_base_qty + line["base_qty"]
        await db.flush()
        for line in lines:
            await adjust_stock(
                db,
                warehouse_id=warehouse_id,
                sku_id=line["sku_id"],
                change_qty=-line["base_qty"],
                biz_type=PURCHASE_RETURN_BIZ,
                biz_no=order.return_no,
                biz_date=day,
                amount=line["amount"],
                created_by=admin_id,
            )
            qty_map[line["sku_id"]] = qty_map.get(line["sku_id"], Decimal("0")) - line["base_qty"]
        await _stamp_logs(db, order.return_no, ts)
        return True

    async def create_sales_return(day: date) -> bool:
        if not audited_sales:
            return False
        target = RNG.choice(audited_sales[-40:])
        candidates = [
            item for item in target["items"] if item.qty - item.returned_qty >= 1
        ]
        if not candidates:
            return False

        lines: list[dict[str, Any]] = []
        total = Decimal("0")
        for item in RNG.sample(candidates, min(len(candidates), RNG.randint(1, 2))):
            remaining = int(item.qty - item.returned_qty)
            qty = Decimal(RNG.randint(1, min(3, remaining)))
            amount = _q(qty * item.unit_price)
            total += amount
            lines.append(
                {
                    "sales_order_item_id": item.id,
                    "sku_id": item.sku_id,
                    "sku_name": item.sku_name,
                    "spec": item.spec,
                    "qty": qty,
                    "unit_price": item.unit_price,
                    "amount": amount,
                }
            )

        ts = _ts(day)
        order = SalesReturn(
            return_no=no_gen.next("XT", day),
            sales_order_id=target["order_id"],
            customer_id=target["customer_id"],
            customer_name=target["customer_name"],
            warehouse_id=warehouse_id,
            return_date=day,
            status=1,
            total_amount=total,
            refund_amount=total,
            remark=RNG.choice((None, "客户退货", "尺码不符")),
            created_by=admin_id,
            created_at=ts,
            updated_at=ts,
            audited_at=_audit_time(ts),
            audited_by=admin_id,
        )
        db.add(order)
        await db.flush()
        for line in lines:
            db.add(SalesReturnItem(return_id=order.id, **line))
            original = next(i for i in target["items"] if i.id == line["sales_order_item_id"])
            original.returned_qty = original.returned_qty + line["qty"]
        await db.flush()
        for line in lines:
            await adjust_stock(
                db,
                warehouse_id=warehouse_id,
                sku_id=line["sku_id"],
                change_qty=line["qty"],
                biz_type=SALES_RETURN_BIZ,
                biz_no=order.return_no,
                biz_date=day,
                amount=line["amount"],
                created_by=admin_id,
            )
            qty_map[line["sku_id"]] = qty_map.get(line["sku_id"], Decimal("0")) + line["qty"]
        await _stamp_logs(db, order.return_no, ts)
        return True

    async def create_stock_check(day: date) -> None:
        picks = RNG.sample(skus, min(len(skus), RNG.randint(30, 50)))
        ts = _ts(day)
        check = StockCheck(
            check_no=no_gen.next("PD", day),
            warehouse_id=warehouse_id,
            check_type=0,
            check_date=day,
            status=1,
            remark="月度抽盘",
            created_by=admin_id,
            created_at=ts,
            updated_at=ts,
            audited_at=_audit_time(ts),
            audited_by=admin_id,
        )
        db.add(check)
        await db.flush()
        for sku in picks:
            info = meta[sku.id]
            book = qty_map.get(sku.id, Decimal("0"))
            delta = (
                Decimal("0")
                if RNG.random() < 0.55
                else Decimal(RNG.choice([-3, -2, -1, 1, 2, 3]))
            )
            actual = max(Decimal("0"), book + delta)
            diff = actual - book
            db.add(
                StockCheckItem(
                    check_id=check.id,
                    sku_id=sku.id,
                    sku_name=info.product_name,
                    spec=info.spec,
                    book_qty=book,
                    actual_qty=actual,
                    diff_qty=diff,
                )
            )
            if diff == 0:
                continue
            await adjust_stock(
                db,
                warehouse_id=warehouse_id,
                sku_id=sku.id,
                change_qty=diff,
                biz_type=GAIN_BIZ if diff > 0 else LOSS_BIZ,
                biz_no=check.check_no,
                biz_date=day,
                created_by=admin_id,
            )
            qty_map[sku.id] = actual
        await _stamp_logs(db, check.check_no, ts)

    day_progress = _Progress(f"逐日生成业务单据（{days + 1} 天）", days + 1)
    for offset in range(days + 1):
        day = start_day + timedelta(days=offset)
        created_purchase = created_sale = created_return = 0
        for _ in range(RNG.randint(2, 4)):
            if await create_purchase(day):
                created_purchase += 1
        for _ in range(RNG.randint(7, 11) + (3 if day.weekday() >= 5 else 0)):
            if await create_sale(day):
                created_sale += 1
        for _ in range(RNG.randint(0, 2)):
            if await create_purchase_return(day):
                created_return += 1
        for _ in range(RNG.randint(0, 2)):
            if await create_sales_return(day):
                created_return += 1
        if offset and offset % 6 == 0:
            await create_stock_check(day)
        await db.commit()
        day_progress.update(
            suffix=(
                f"{day:%m-%d} 采购 {created_purchase} / 销售 {created_sale} / 退货 {created_return}"
            )
        )
    day_progress.close()

    await db.commit()


async def _summary(db: AsyncSession) -> list[tuple[str, int]]:
    rows: list[tuple[str, int]] = []
    for table in Base.metadata.sorted_tables:
        count = (await db.execute(text(f"SELECT COUNT(*) FROM `{table.name}`"))).scalar_one()
        rows.append((table.name, int(count)))
    return rows


async def _main(days: int) -> None:
    settings = get_settings()
    started = perf_counter()
    print(f"目标数据库：{settings.MYSQL_HOST}:{settings.MYSQL_PORT}/{settings.MYSQL_DATABASE}")
    print("[1/3] 清空全部数据表并重置自增")
    await truncate_all()
    print("      完成")

    try:
        async with SessionLocal() as db:
            print("[2/3] 写入 RBAC 种子（菜单 / 按钮 / admin / 默认仓库）")
            await run_seed(db)
            admin = (
                await db.execute(select(User).where(User.username == "admin"))
            ).scalar_one()
            print(f"[3/3] 生成基础资料、期初库存与近 {days + 1} 天业务单据")
            await generate(db, admin.id, days)
            summary = await _summary(db)
    finally:
        await engine.dispose()

    elapsed = perf_counter() - started
    print(f"\n演示数据生成完成，用时 {elapsed:.1f}s，各表行数：")
    for name, count in summary:
        print(f"  {name:<28}{count:>8}")
    print(f"\n登录账号：admin / {settings.ADMIN_INITIAL_PASSWORD}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="清空数据库并生成近一个月的进销存演示数据（危险操作）"
    )
    parser.add_argument("--yes", "-y", action="store_true", help="跳过交互确认")
    parser.add_argument("--days", type=int, default=30, help="业务数据覆盖最近多少天，默认 30")
    args = parser.parse_args()

    # adjust_stock 用 INSERT IGNORE 兜底建库存行，重复键告警是预期行为，不打印
    logging.getLogger("asyncmy").setLevel(logging.ERROR)

    database = get_settings().MYSQL_DATABASE
    if not args.yes:
        if not sys.stdin.isatty():
            print(
                f"即将清空数据库 {database} 的全部数据，非交互环境请追加 --yes 确认。",
                file=sys.stderr,
            )
            sys.exit(1)
        answer = input(f"将清空数据库 {database} 的全部数据并重建演示数据，确认继续？(yes/no) ")
        if answer.strip().lower() not in ("yes", "y"):
            print("已取消")
            return

    asyncio.run(_main(args.days))


if __name__ == "__main__":
    main()
