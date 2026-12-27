import frappe
from frappe import _
from erpnext.accounts.utils import unlink_ref_doc_from_payment_entries

from loyalpet.events.sales_invoice import cancel_auto_payment_entries

EDITABLE_DOCTYPES = ("Purchase Invoice", "Sales Invoice")


@frappe.whitelist()
def cancel_and_amend(doctype, name):
	"""تعديل فاتورة معتمدة: إلغاء + نسخة معدّلة (مسودة) بنفس التاريخ والوقت.
	الإلغاء بيرجّع المخزن والقيود، واعتماد النسخة بيسجّلها من جديد، وERPNext
	بيعيد حساب تكلفة المبيعات اللي بعدها (Repost Item Valuation)."""
	if doctype not in EDITABLE_DOCTYPES:
		frappe.throw(_("التعديل متاح لفواتير الشراء والبيع بس"))

	doc = frappe.get_doc(doctype, name)
	doc.check_permission("cancel")
	if doc.docstatus != 1:
		frappe.throw(_("الفاتورة لازم تكون معتمدة"))
	if frappe.db.exists(doctype, {"amended_from": name}):
		frappe.throw(_("الفاتورة دي اتعدّلت قبل كده"))

	if doctype == "Sales Invoice" and not doc.is_return:
		# لازم قبل فك الربط: السند التلقائي بيتعرف بربطه بالفاتورة
		cancel_auto_payment_entries(doc)

	# باقي الأقساط/الدفعات المربوطة تنفك (وما تتلغاش) عشان الإلغاء يعدّي مهما
	# كان إعداد Accounts Settings، وترجع تتخصم من النسخة الجديدة.
	unlink_ref_doc_from_payment_entries(doc)
	doc.reload()
	doc.flags.loyalpet_invoice_edit = True
	doc.cancel()

	new = frappe.copy_doc(doc)
	new.amended_from = doc.name
	# من غيرها ERPNext بيحط تاريخ النهارده ويلخبط ترتيب المخزن والقيود
	new.set_posting_time = 1
	new.posting_date = doc.posting_date
	new.posting_time = doc.posting_time
	if doctype == "Purchase Invoice":
		new.allocate_advances_automatically = 1
	new.insert()
	return new.name
