"""
تحديث فوري لكميات مخزن التطبيق (Stores - LP) عند لارافيل.

Bin بيتحدّث بـ db_set فالويب هوك العادي ما بيشتغلش عليه. بدل كده بنجمع الأصناف
اللي اتأثرت خلال الطلب (request/job)، وبعد الـ commit نبعت قراءة Bin الحالية ليها.

reserved_qty اللي بيوصل لارافيل = المحجوز في Bin (طلبات معتمدة) + كميات طلبات
التطبيق اللي لسه مسودة (قيد التجهيز / بانتظار تأكيد الحوالة)، لأن الطلب في
الحالتين دول مش معتمد فما بيحجزش في Bin، ومن غيرها زبونين ياخدوا نفس الحبة.
"""
import frappe
from frappe import _
from frappe.utils import flt

from loyalpet.api.orders import STATE_AWAITING_TRANSFER, STATE_PREPARING

APP_WAREHOUSE = "Stores - LP"
OPEN_DRAFT_STATES = (STATE_PREPARING, STATE_AWAITING_TRANSFER)
QUEUE_FLAG = "loyalpet_stock_push_items"


# ---------------------------------------------------------------- الكميات

def pending_draft_order_qty(item_codes, exclude_order=None):
	"""كميات طلبات التطبيق المفتوحة اللي لسه مسودة، لكل صنف مخزني (الباقات بمكوّناتها)."""
	if not item_codes:
		return {}
	params = {
		"items": tuple(item_codes),
		"states": OPEN_DRAFT_STATES,
		"warehouse": APP_WAREHOUSE,
		"exclude": exclude_order or "",
	}
	rows = frappe.db.sql(
		"""
		select soi.item_code, sum(soi.stock_qty) as qty
		from `tabSales Order Item` soi
		join `tabSales Order` so on so.name = soi.parent
		join `tabItem` it on it.name = soi.item_code and it.is_stock_item = 1
		where so.docstatus = 0 and so.custom_workflow_state in %(states)s and so.name != %(exclude)s
			and soi.warehouse = %(warehouse)s and soi.item_code in %(items)s
		group by soi.item_code
		union all
		select pi.item_code, sum(pi.qty) as qty
		from `tabPacked Item` pi
		join `tabSales Order` so on so.name = pi.parent and pi.parenttype = 'Sales Order'
		where so.docstatus = 0 and so.custom_workflow_state in %(states)s and so.name != %(exclude)s
			and pi.warehouse = %(warehouse)s and pi.item_code in %(items)s
		group by pi.item_code
		""",
		params,
		as_dict=True,
	)
	pending = {}
	for r in rows:
		pending[r.item_code] = pending.get(r.item_code, 0) + flt(r.qty)
	return pending


def _bins(item_codes, for_update=False):
	"""{item_code: (actual_qty, reserved_qty)} في مخزن التطبيق. الصنف من غير Bin = صفر."""
	rows = frappe.db.sql(
		f"""select item_code, actual_qty, reserved_qty from `tabBin`
		where warehouse = %s and item_code in %s {"for update" if for_update else ""}""",
		(APP_WAREHOUSE, tuple(item_codes)),
		as_dict=True,
	)
	found = {r.item_code: (flt(r.actual_qty), flt(r.reserved_qty)) for r in rows}
	return {item: found.get(item, (0.0, 0.0)) for item in item_codes}


def get_app_stock(item_codes):
	item_codes = sorted(set(item_codes))
	if not item_codes:
		return []
	bins = _bins(item_codes)
	pending = pending_draft_order_qty(item_codes)
	return [
		{
			"item_code": item,
			"warehouse": APP_WAREHOUSE,
			"actual_qty": bins[item][0],
			"reserved_qty": bins[item][1] + pending.get(item, 0),
		}
		for item in item_codes
	]


def order_stock_needs(doc):
	"""اللي الطلب محتاجه من المخزن: الأصناف المخزنية بوحدة المخزن، والباقات بمكوّناتها."""
	needs = {}
	for row in doc.items:
		if (row.warehouse or APP_WAREHOUSE) == APP_WAREHOUSE and frappe.get_cached_value(
			"Item", row.item_code, "is_stock_item"
		):
			needs[row.item_code] = needs.get(row.item_code, 0) + flt(row.stock_qty or row.qty)
	for p in doc.get("packed_items") or []:
		if (p.warehouse or APP_WAREHOUSE) == APP_WAREHOUSE:
			needs[p.item_code] = needs.get(p.item_code, 0) + flt(p.qty)
	return needs


def check_order_stock(doc):
	"""يرفض طلب التطبيق لو الكمية أكبر من المتوفر في Stores - LP. بيقفل صفوف Bin
	للأصناف دي لحد الـ commit، فطلبين في نفس اللحظة على آخر حبة ما يعدّوش الاتنين."""
	needs = order_stock_needs(doc)
	if not needs:
		return
	bins = _bins(sorted(needs), for_update=True)
	# الطلب نفسه متسجل مسودة فعلاً (الفحص بعد insert/save)، فما يتحسبش على نفسه
	pending = pending_draft_order_qty(needs.keys(), exclude_order=doc.name)
	short = []
	for item, qty in needs.items():
		actual, reserved = bins[item]
		available = actual - reserved - pending.get(item, 0)
		if qty > available + 1e-9:
			name, uom = frappe.get_cached_value("Item", item, ["item_name", "stock_uom"])
			short.append(_("{0}: المتبقي {1} {2}").format(name, frappe.format(max(available, 0), "Float"), uom))
	if short:
		# نص عادي من غير HTML: الرسالة بتوصل للزبون عن طريق لارافيل
		frappe.throw(
			_("الكمية المطلوبة مش متوفرة في المخزن:") + "\n" + "\n".join(short),
			title=_("الكمية غير متوفرة"),
		)


# ---------------------------------------------------------------- الإرسال

def queue_push(item_codes):
	item_codes = {i for i in item_codes if i}
	if not item_codes or frappe.flags.in_install or frappe.flags.in_migrate:
		return
	frappe.flags.setdefault(QUEUE_FLAG, set()).update(item_codes)
	# بيتضاف كل مرة: لو حصل rollback الـ callbacks بتتمسح، و_flush نفسها idempotent
	frappe.db.after_commit.add(_flush)


def _flush():
	items = frappe.flags.pop(QUEUE_FLAG, None)
	if items:
		frappe.enqueue(
			"loyalpet.events.stock_sync.push_stock", queue="default", item_codes=sorted(items)
		)


def push_stock(item_codes):
	from loyalpet.events.webhook_utils import _send_signed_payload

	secret = frappe.conf.get("loyalpet_webhook_secret")
	url = frappe.conf.get("loyalpet_backend_url")
	if not secret or not url:
		frappe.log_error("loyalpet_webhook_secret/loyalpet_backend_url missing", "LoyalPet Stock Sync")
		return
	_send_signed_payload(url, secret, {"doctype": "Bin", "items": get_app_stock(item_codes)})


# ---------------------------------------------------------------- hooks

def on_stock_ledger_entry(doc, method):
	# إلغاء أي مستند مخزني بيعمل قيود عكسية جديدة (submit)، فده بيغطي الإلغاء كمان
	if doc.warehouse == APP_WAREHOUSE:
		queue_push([doc.item_code])


def on_sales_order_change(doc, method):
	queue_push(order_stock_needs(doc).keys())
