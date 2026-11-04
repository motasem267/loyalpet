import frappe
from frappe import _
from frappe.utils import getdate, today

CANCELLED_STATE = "ملغي"


def has_package_item(item_codes):
	"""باقة = صنف عنده Product Bundle وcustom_show_in_app=1 على الـ Bundle نفسها
	(مش على الصنف) — أصناف الأوزان (نص كيلو، كيلو...) بندلات برضو لكن
	show_in_app بتاعهم مطفي، فمش بيتصنفوا كباقات."""
	item_codes = list({c for c in item_codes if c})
	if not item_codes:
		return False
	return bool(frappe.get_all(
		"Product Bundle",
		filters={"new_item_code": ["in", item_codes], "custom_show_in_app": 1},
		limit=1,
	))


def get_coupon_or_throw(coupon_code):
	name = frappe.db.get_value("Coupon Code", {"coupon_code": coupon_code}, "name")
	if not name:
		frappe.throw(_("الكوبون غير موجود"))
	return frappe.get_doc("Coupon Code", name)


def check_coupon_validity(coupon, customer, item_codes):
	"""فحوصات صلاحية الكوبون بالكامل — رسائلها عربية وبتتعرض للزبون زي ما هي."""
	if has_package_item(item_codes):
		frappe.throw(_("الكوبونات ما تنطبقش على الطلبات اللي فيها باقات"))

	today_date = getdate(today())
	if coupon.valid_from and coupon.valid_from > today_date:
		frappe.throw(_("الكوبون منتهي أو لسه ما بداش"))
	if coupon.valid_upto and coupon.valid_upto < today_date:
		frappe.throw(_("الكوبون منتهي أو لسه ما بداش"))
	if coupon.maximum_use and coupon.used >= coupon.maximum_use:
		frappe.throw(_("الكوبون خلص (وصل الحد الأقصى)"))

	if coupon.get("custom_max_uses_per_customer"):
		used_by_customer = frappe.db.count("Sales Order", {
			"customer": customer,
			"coupon_code": coupon.name,
			"custom_workflow_state": ["!=", CANCELLED_STATE],
		})
		if used_by_customer >= coupon.custom_max_uses_per_customer:
			frappe.throw(_("استعملت الكوبون هذا قبل"))

	if coupon.get("custom_first_order_only"):
		has_previous_order = frappe.db.exists("Sales Order", {
			"customer": customer,
			"custom_workflow_state": ["!=", CANCELLED_STATE],
		})
		if has_previous_order:
			frappe.throw(_("الكوبون لأول طلب بس"))


def discount_info(pricing_rule_name):
	pr = frappe.db.get_value(
		"Pricing Rule", pricing_rule_name,
		["rate_or_discount", "discount_percentage", "discount_amount"], as_dict=True,
	)
	if pr and pr.rate_or_discount == "Discount Amount":
		return "amount", pr.discount_amount
	return "percentage", (pr.discount_percentage if pr else 0)


def increment_usage(coupon_name):
	from erpnext.accounts.doctype.pricing_rule.utils import update_coupon_code_count
	update_coupon_code_count(coupon_name, "used")


def decrement_usage(coupon_name):
	from erpnext.accounts.doctype.pricing_rule.utils import update_coupon_code_count
	update_coupon_code_count(coupon_name, "cancelled")


@frappe.whitelist()
def validate_coupon(erp_customer_id, coupon_code, items):
	"""
	بيبني Sales Order في الذاكرة من غير حفظ عشان يحسب الخصم بنفس طريقة
	الطلب الحقيقي بالظبط، وبيرجعه بالكامل عن طريق savepoint.
	POST /api/method/loyalpet.api.coupons.validate_coupon
	"""
	if not frappe.db.exists("Customer", erp_customer_id):
		frappe.throw(_("العميل غير موجود"), frappe.DoesNotExistError)

	items = frappe.parse_json(items) if isinstance(items, str) else items
	if not items:
		frappe.throw(_("يجب أن يحتوي الطلب على صنف واحد على الأقل"))

	item_codes = [i["item_code"] for i in items]
	coupon = get_coupon_or_throw(coupon_code)
	check_coupon_validity(coupon, erp_customer_id, item_codes)

	savepoint = "loyalpet_validate_coupon"
	frappe.db.savepoint(savepoint)
	try:
		temp = frappe.new_doc("Sales Order")
		temp.customer = erp_customer_id
		temp.delivery_date = frappe.utils.add_days(frappe.utils.today(), 3)
		temp.order_type = "Sales"
		temp.coupon_code = coupon.name
		for item in items:
			row = {"item_code": item["item_code"], "qty": item["qty"]}
			if item.get("rate"):
				row["rate"] = item["rate"]
			temp.append("items", row)
		temp.insert(ignore_permissions=True)

		discount_type, discount_value = discount_info(coupon.pricing_rule)
		result = {
			"coupon_code": coupon.coupon_code,
			"title": coupon.coupon_name,
			"discount_type": discount_type,
			"discount_value": discount_value,
			"discount_amount": temp.discount_amount,
			"net_total": temp.net_total,
		}
	finally:
		frappe.db.rollback(save_point=savepoint)

	return result
