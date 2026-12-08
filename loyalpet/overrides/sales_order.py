import frappe
from frappe import _
from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
from erpnext.accounts.party import get_party_account
from erpnext.selling.doctype.sales_order.sales_order import SalesOrder

from loyalpet.api.orders import (
	BANK_TRANSFER,
	SALES_ORDER_WEBHOOK,
	STATE_AWAITING_TRANSFER,
	STATE_OUT_FOR_DELIVERY,
	STATE_UNDER_REVIEW,
)
from loyalpet.events.webhook_utils import notify_webhook

TRANSFER_MODE_OF_PAYMENT = "حوالة"

# الموظف يقدر يعدّل محتوى الطلب من الديسك بس في الحالتين دول — غير كده
# مقفول (الطلب بدأ يتجهز فعليًا أو خلص). ده منفصل تمامًا عن EDITABLE_STATES
# بتاعة الزبون في loyalpet.api.orders (صلاحيات مختلفة لجهتين مختلفتين).
DESK_CONTENT_EDITABLE_STATES = (STATE_UNDER_REVIEW, STATE_OUT_FOR_DELIVERY)

# الحقول اللي بتتحسب "محتوى" للطلب -- أي تغيير فيهم برا الحالتين فوق يترفض
CONTENT_FIELDS = (
	"custom_recipient_name", "custom_recipient_phone", "custom_delivery_address",
	"delivery_date", "custom_notes", "custom_payment_method", "coupon_code",
)


class CustomSalesOrder(SalesOrder):
	def validate(self):
		# ERPNext 15 bug: taxes child table is None when doc is built from JSON without taxes field
		if self.get("taxes") is None:
			self.set("taxes", [])

		super().validate()
		self._guard_content_edit()

	def _guard_content_edit(self):
		"""تعديل محتوى الطلب (الأصناف، العنوان، طريقة الدفع...) من الديسك
		مسموح بس في "قيد المراجعة" و"قيد التوصيل". تغيير custom_workflow_state
		نفسه (أزرار الـ Workflow) مش "محتوى"، فمسموح من أي حالة."""
		if self.is_new():
			return
		before = self.get_doc_before_save()
		if not before or before.custom_workflow_state in DESK_CONTENT_EDITABLE_STATES:
			return
		if self._content_changed(before):
			frappe.throw(
				_("مينفعش تعدّل محتوى الطلب في الحالة دي ({0})").format(before.custom_workflow_state)
			)

	def _content_changed(self, before):
		items_before = [(i.item_code, i.qty, i.rate) for i in before.items]
		items_after = [(i.item_code, i.qty, i.rate) for i in self.items]
		if items_before != items_after:
			return True
		return any(self.get(f) != before.get(f) for f in CONTENT_FIELDS)

	def on_update(self):
		super().on_update()
		if self._is_transfer_confirmation():
			self._create_transfer_payment_entry()

	# الويب هوك "LoyalPet Sales Order Sync" مربوط بـ on_update، وفرابي ما بيشغّلهوش
	# لما الطلب المعتمد يتنقل بين حالاته (on_update_after_submit) ولا وقت الإلغاء
	# (on_cancel)، فلارافيل ما كانش بيعرف بـ "تم الاستلام"/"تعذر الاستلام"/"ملغي".
	def on_update_after_submit(self):
		super().on_update_after_submit()
		self._notify_state_change()

	def on_cancel(self):
		super().on_cancel()
		self._notify_state_change()

	def _notify_state_change(self):
		if self.has_value_changed("custom_workflow_state"):
			notify_webhook(self, SALES_ORDER_WEBHOOK)

	def _is_transfer_confirmation(self):
		"""الموظف طابق الإيصال ونقل الطلب "بانتظار تأكيد الحوالة" -> "قيد المراجعة"
		(عن طريق الـ Workflow). تنقّل الزبون بين الحالتين ما يمرش من هني، لأنه
		بيحصل مباشرة على الداتابيز (loyalpet.api.orders._set_state)."""
		before = self.get_doc_before_save()
		return (
			before
			and before.custom_workflow_state == STATE_AWAITING_TRANSFER
			and self.custom_workflow_state == STATE_UNDER_REVIEW
			and self.custom_payment_method == BANK_TRANSFER
			and not self.custom_transfer_payment_entry
		)

	def _create_transfer_payment_entry(self):
		"""الطلب لسه Draft فما ينفعش يتربط بالـ Payment Entry، فالفلوس تتسجل
		كدفعة مقدمة (Advance) على الزبون، وتتخصم من الفاتورة وقت الفوترة
		(loyalpet.events.sales_invoice.before_validate)."""
		today = frappe.utils.today()
		amount = self.rounded_total or self.grand_total

		pe = frappe.new_doc("Payment Entry")
		pe.payment_type = "Receive"
		pe.company = self.company
		pe.posting_date = today
		pe.mode_of_payment = TRANSFER_MODE_OF_PAYMENT
		pe.party_type = "Customer"
		pe.party = self.customer
		pe.paid_from = get_party_account("Customer", self.customer, self.company)
		pe.paid_to = get_bank_cash_account(TRANSFER_MODE_OF_PAYMENT, self.company)["account"]
		pe.paid_amount = amount
		pe.received_amount = amount
		pe.reference_no = self.name
		pe.reference_date = today
		pe.remarks = f"حوالة مصرفية للطلب {self.name}"
		pe.flags.ignore_permissions = True
		pe.insert()
		pe.submit()

		self.db_set("custom_transfer_payment_entry", pe.name, update_modified=False)
