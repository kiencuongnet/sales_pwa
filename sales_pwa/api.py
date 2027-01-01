# -*- coding: utf-8 -*-
"""
Backend API cho ứng dụng ERPNext Sales & Debt PWA (Custom Frappe App: sales_pwa).
Đặt file này tại: apps/sales_pwa/sales_pwa/api.py
Tất cả các hàm đều sử dụng session authentication mặc định của Frappe (@frappe.whitelist()).
"""

import json
import frappe
from frappe import _
from frappe.utils import flt, nowdate, getdate, date_diff
from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry


def _get_default_company():
    """Lấy Company mặc định của người dùng hoặc của hệ thống."""
    company = frappe.defaults.get_user_default("Company")
    if not company:
        company = frappe.db.get_single_value("Global Defaults", "default_company")
    return company


@frappe.whitelist()
def get_init_data(warehouse=None):
    """
    1. API gom dữ liệu khi mở app (Giảm số lượng request trên mạng 4G).
    Trả về: thông tin user, danh sách sản phẩm kèm tồn kho & giá bán chuẩn, danh sách khách hàng.
    """
    try:
        company = _get_default_company()
        default_price_list = (
            frappe.db.get_single_value("Selling Settings", "selling_price_list")
            or "Standard Selling"
        )

        # Lấy danh sách sản phẩm đang bán
        items = frappe.get_all(
            "Item",
            filters={"disabled": 0, "is_sales_item": 1},
            fields=[
                "name as item_code",
                "item_name",
                "item_group",
                "stock_uom as uom",
                "image",
                "description",
            ],
            limit_page_length=500,
        )

        item_codes = [i.item_code for i in items]

        # Lấy tồn kho thực tế từ bảng Bin
        stock_map = {}
        if item_codes:
            bin_filters = {"item_code": ["in", item_codes]}
            if warehouse:
                bin_filters["warehouse"] = warehouse
            bins = frappe.get_all(
                "Bin",
                filters=bin_filters,
                fields=["item_code", "actual_qty"],
            )
            for b in bins:
                stock_map[b.item_code] = stock_map.get(b.item_code, 0.0) + flt(b.actual_qty)

        # Lấy giá bán từ Item Price theo bảng giá mặc định
        price_map = {}
        if item_codes:
            prices = frappe.get_all(
                "Item Price",
                filters={
                    "item_code": ["in", item_codes],
                    "price_list": default_price_list,
                    "selling": 1,
                },
                fields=["item_code", "price_list_rate"],
            )
            for p in prices:
                price_map[p.item_code] = flt(p.price_list_rate)

        # Gộp tồn kho và giá vào danh sách items
        for item in items:
            item["stock"] = flt(stock_map.get(item.item_code, 0.0))
            item["rate"] = flt(price_map.get(item.item_code, 0.0))

        return {
            "status": "success",
            "user": frappe.session.user,
            "full_name": frappe.utils.get_fullname(frappe.session.user),
            "company": company,
            "default_price_list": default_price_list,
            "items": items,
        }
    except Exception as e:
        frappe.log_error(frappe.get_traceback(), "PWA get_init_data error")
        frappe.throw(_("Không thể tải dữ liệu khởi tạo: {0}").format(str(e)))


@frappe.whitelist()
def get_customers_debt():
    """
    2. Lấy danh sách khách hàng kèm tổng dư nợ hiện tại và số ngày quá hạn (từ Sales Invoice).
    """
    try:
        company = _get_default_company()
        today = getdate(nowdate())

        customers = frappe.get_all(
            "Customer",
            filters={"disabled": 0},
            fields=[
                "name as customer",
                "customer_name",
                "customer_group",
                "default_price_list",
                "mobile_no",
            ],
            limit_page_length=500,
        )

        # Lấy toàn bộ Sales Invoice chưa thanh toán hết
        unpaid_invoices = frappe.get_all(
            "Sales Invoice",
            filters={
                "docstatus": 1,
                "outstanding_amount": [">", 0],
                "company": company,
            },
            fields=["name", "customer", "due_date", "outstanding_amount"],
        )

        debt_map = {}
        overdue_map = {}
        count_map = {}

        for inv in unpaid_invoices:
            cust = inv.customer
            debt_map[cust] = debt_map.get(cust, 0.0) + flt(inv.outstanding_amount)
            count_map[cust] = count_map.get(cust, 0) + 1
            if inv.due_date and getdate(inv.due_date) < today:
                overdue_days = date_diff(today, inv.due_date)
                overdue_map[cust] = max(overdue_map.get(cust, 0), overdue_days)

        result = []
        for c in customers:
            cust_id = c.customer
            result.append(
                {
                    "customer": cust_id,
                    "customer_name": c.customer_name,
                    "customer_group": c.customer_group,
                    "price_list": c.default_price_list or "Standard Selling",
                    "mobile_no": c.mobile_no or "",
                    "total_debt": flt(debt_map.get(cust_id, 0.0)),
                    "invoice_count": count_map.get(cust_id, 0),
                    "max_overdue_days": overdue_map.get(cust_id, 0),
                }
            )

        # Sắp xếp khách nợ nhiều nhất lên đầu
        result.sort(key=lambda x: x["total_debt"], reverse=True)
        return {"status": "success", "customers": result}
    except Exception as e:
        frappe.log_error(frappe.get_traceback(), "PWA get_customers_debt error")
        frappe.throw(_("Không thể tải công nợ khách hàng: {0}").format(str(e)))


@frappe.whitelist()
def get_customer_unpaid_invoices(customer):
    """
    3. Lấy chi tiết các hóa đơn chưa thanh toán của 1 khách hàng (sắp xếp cũ nhất trước - FIFO).
    """
    if not customer:
        frappe.throw(_("Vui lòng chọn khách hàng."))

    today = getdate(nowdate())
    invoices = frappe.get_all(
        "Sales Invoice",
        filters={
            "customer": customer,
            "docstatus": 1,
            "outstanding_amount": [">", 0],
        },
        fields=[
            "name",
            "posting_date",
            "due_date",
            "grand_total",
            "outstanding_amount",
        ],
        order_by="posting_date asc, creation asc",  # FIFO
    )

    for inv in invoices:
        inv["due_days"] = date_diff(inv.due_date, today) if inv.due_date else 0

    return {"status": "success", "invoices": invoices}


@frappe.whitelist()
def create_quick_sale(payload):
    """
    4. Tạo nhanh Sales Order hoặc Sales Invoice từ giỏ hàng PWA.
    payload (JSON/dict):
    {
        "customer": "KH001",
        "doc_type": "Sales Invoice" | "Sales Order",
        "submit": true | false,
        "update_stock": true | false,
        "warehouse": "Kho Chinh - ABC",
        "items": [
            {"item_code": "TON-045", "qty": 45, "rate": 98000, "description": "4.5m x 10 tam"}
        ]
    }
    """
    if isinstance(payload, str):
        payload = json.loads(payload)

    customer = payload.get("customer")
    doc_type = payload.get("doc_type", "Sales Invoice")
    submit_doc = bool(payload.get("submit", False))
    update_stock = bool(payload.get("update_stock", True))
    warehouse = payload.get("warehouse")
    items = payload.get("items", [])

    if not customer or not items:
        frappe.throw(_("Thiếu thông tin khách hàng hoặc danh sách sản phẩm."))

    if doc_type not in ("Sales Order", "Sales Invoice"):
        frappe.throw(_("Loại chứng từ không hợp lệ."))

    try:
        doc = frappe.new_doc(doc_type)
        doc.customer = customer
        doc.company = _get_default_company()

        if doc_type == "Sales Order":
            doc.delivery_date = payload.get("delivery_date") or nowdate()
        else:
            doc.posting_date = nowdate()
            doc.update_stock = 1 if update_stock else 0

        for item in items:
            row = {
                "item_code": item.get("item_code"),
                "qty": flt(item.get("qty")),
                "rate": flt(item.get("rate")),
            }
            if item.get("description"):
                row["description"] = item.get("description")
            if warehouse:
                row["warehouse"] = warehouse
            doc.append("items", row)

        doc.insert()
        if submit_doc:
            doc.submit()

        frappe.db.commit()
        return {
            "status": "success",
            "doctype": doc_type,
            "name": doc.name,
            "grand_total": flt(doc.grand_total),
            "docstatus": doc.docstatus,
        }
    except Exception as e:
        frappe.db.rollback()
        frappe.log_error(frappe.get_traceback(), "PWA create_quick_sale error")
        frappe.throw(_("Lỗi khi tạo chứng từ: {0}").format(str(e)))


@frappe.whitelist()
def create_debt_payment(payload):
    """
    5. Tạo & Submit Payment Entry thu tiền công nợ, tự động cấn trừ hóa đơn FIFO.
    payload (JSON/dict):
    {
        "customer": "KH001",
        "paid_amount": 15000000,
        "mode_of_payment": "Cash" | "Bank Transfer",
        "reference_no": "CK-12345"
    }
    """
    if isinstance(payload, str):
        payload = json.loads(payload)

    customer = payload.get("customer")
    paid_amount = flt(payload.get("paid_amount", 0))
    mode_of_payment = payload.get("mode_of_payment", "Cash")
    reference_no = payload.get("reference_no") or ""

    if not customer or paid_amount <= 0:
        frappe.throw(_("Vui lòng nhập khách hàng và số tiền thu hợp lệ."))

    try:
        # Lấy các hóa đơn chưa thanh toán theo thứ tự cũ nhất trước (FIFO)
        unpaid_invoices = frappe.get_all(
            "Sales Invoice",
            filters={
                "customer": customer,
                "docstatus": 1,
                "outstanding_amount": [">", 0],
            },
            fields=["name", "outstanding_amount"],
            order_by="posting_date asc, creation asc",
        )

        if not unpaid_invoices:
            frappe.throw(_("Khách hàng này hiện không có hóa đơn nào còn nợ."))

        # Sử dụng helper chuẩn của ERPNext để khởi tạo Payment Entry từ hóa đơn đầu tiên
        first_inv = unpaid_invoices[0].name
        pe = get_payment_entry("Sales Invoice", first_inv)
        pe.posting_date = nowdate()
        pe.mode_of_payment = mode_of_payment
        pe.paid_amount = paid_amount
        pe.received_amount = paid_amount
        if reference_no:
            pe.reference_no = reference_no
            pe.reference_date = nowdate()

        # Phân bổ lại danh sách references theo đúng thuật toán FIFO
        pe.set("references", [])
        remaining = paid_amount
        for inv in unpaid_invoices:
            if remaining <= 0:
                break
            allocated = min(remaining, flt(inv.outstanding_amount))
            pe.append(
                "references",
                {
                    "reference_doctype": "Sales Invoice",
                    "reference_name": inv.name,
                    "allocated_amount": allocated,
                },
            )
            remaining -= allocated

        pe.insert()
        pe.submit()
        frappe.db.commit()

        return {
            "status": "success",
            "payment_entry": pe.name,
            "paid_amount": paid_amount,
            "unallocated_amount": flt(pe.unallocated_amount),
        }
    except Exception as e:
        frappe.db.rollback()
        frappe.log_error(frappe.get_traceback(), "PWA create_debt_payment error")
        frappe.throw(_("Lỗi khi tạo phiếu thu: {0}").format(str(e)))