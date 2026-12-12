import app.models as m
from app.core.db import Base


def test_catalog_tables_registered() -> None:
    for name in ("biz_category", "biz_product", "biz_sku", "biz_supplier", "biz_customer", "biz_warehouse"):
        assert name in Base.metadata.tables


def test_sku_defaults_and_fk() -> None:
    cols = Base.metadata.tables["biz_sku"].c
    assert cols["purchase_ratio"].default.arg == 1
    assert cols["purchase_ratio"].type.precision == 12
    fks = list(Base.metadata.tables["biz_sku"].foreign_keys)
    assert any(fk.target_fullname == "biz_product.id" for fk in fks)
    assert m.Sku.__tablename__ == "biz_sku"


def test_stock_tables_constraints() -> None:
    t = Base.metadata.tables
    assert {"biz_stock", "biz_stock_log", "biz_stock_check", "biz_stock_check_item"} <= set(t)
    assert any(c.name == "uq_stock_wh_sku" for c in t["biz_stock"].constraints)
    assert any("qty" in str(c.sqltext) for c in t["biz_stock"].constraints if c.__class__.__name__ == "CheckConstraint")
    log_cols = t["biz_stock_log"].c
    assert "biz_date" in log_cols and "biz_type" in log_cols and "amount" in log_cols
    # 未实盘状态必须可表达，Task 10 审核守卫依赖它
    assert t["biz_stock_check_item"].c["actual_qty"].nullable is True


def test_purchase_tables() -> None:
    t = Base.metadata.tables
    assert {"biz_purchase_order", "biz_purchase_order_item", "biz_purchase_return", "biz_purchase_return_item"} <= set(t)
    assert "warehouse_id" in t["biz_purchase_order"].c
    item = t["biz_purchase_order_item"].c
    assert {"qty", "unit", "ratio", "base_qty", "unit_price", "amount", "returned_base_qty"} <= set(item.keys())


def test_sales_tables() -> None:
    t = Base.metadata.tables
    assert {"biz_sales_order", "biz_sales_order_item", "biz_sales_return", "biz_sales_return_item"} <= set(t)
    order = t["biz_sales_order"].c
    assert {"customer_id", "customer_name", "discount_amount", "payable_amount", "paid_amount", "pay_method"} <= set(order.keys())
    assert t["biz_sales_order"].c["customer_id"].nullable is True
