import frappe
from frappe import _
from frappe.utils import flt

from loyalpet.api.coupons import (
	check_coupon_validity,
	decrement_usage,
	get_coupon_or_throw,
	has_package_item,
	increment_usage,
)
from loyalpet.events.wallet import has_sufficient_balance
from loyalpet.events.webhook_utils import notify_webhook

STATE_PREPARING = "قيد التجهيز"
STATE_AWAITING_TRANSFER = "بانتظار تأكيد الحوالة"
STATE_OUT_FOR_DELIVERY = "قيد التوصيل"
STATE_CANCELLED = "ملغي"
# الحالات اللي الزبون يقدر يعدّل ويلغي فيها (الاثنين Draft في الـ Workflow)
EDITABLE_STATES = (STATE_PREPARING, STATE_AWAITING_TRANSFER)

PAYMENT_METHODS = ("cash_on_delivery", "wallet", "card_on_delivery", "bank_transfer")
BANK_TRANSFER = "bank_transfer"

SALES_ORDER_WEBHOOK = "LoyalPet Sales Order Sync"


@frappe.whitelist()
def create_sales_order(customer_id, items, payment_method, recipient_name,
						recipient_phone, delivery_address, notes=None, delivery_date=None,
						transfer_receipt=None, coupon_code=None):
	"""
	إنشاء Sales Order من Laravel — يتسجل "قيد التجهيز" وينتظر موافقة الموظف،
	ومع الحوالة يتسجل "بانتظار تأكيد الحوالة" لين الموظف يطابق الإيصال.
	الخصم الفعلي من المحفظة بيحصل بعدين وقت الفوترة، هنا بس فحص مبدئي للرصيد.
	POST /api/method/loyalpet.api.orders.create_sales_order
	"""
	if not frappe.db.exists("Customer", customer_id):
		frappe.throw(_("العميل غير موجود"), frappe.DoesNotExistError)
	_validate_payment_method(payment_method)

	coupon = None
	if coupon_code:
		item_codes = [i["item_code"] for i in (frappe.parse_json(items) if isinstance(items, str) else items)]
		coupon = get_coupon_or_throw(coupon_code)
		check_coupon_validity(coupon, customer_id, item_codes)

	doc = frappe.new_doc("Sales Order")
	doc.customer = customer_id
	doc.delivery_date = delivery_date or frappe.utils.add_days(frappe.utils.today(), 3)
	doc.order_type = "Sales"
	doc.custom_from_app = 1
	doc.custom_payment_method = payment_method
	doc.custom_recipient_name = recipient_name
	doc.custom_recipient_phone = recipient_phone
	doc.custom_delivery_address = delivery_address
	doc.custom_notes = notes
	doc.custom_workflow_state = STATE_PREPARING
	if coupon:
		doc.coupon_code = coupon.name
	if payment_method == BANK_TRANSFER:
		_set_transfer_receipt(doc, transfer_receipt)
	_set_items(doc, items)

	# الـ Workflow ما يسمحش بإنشاء مستند في حالة غير الأولى، فالطلب يتسجل
	# "قيد التجهيز" وبعدين ينقل للحوالة مباشرة على الداتابيز.
	doc.insert(ignore_permissions=True)
	# بعد insert عشان الباقات تتفك لمكوّناتها (packed_items) والكميات بوحدة المخزن
	_check_stock(doc)
	# بعد insert عشان grand_total يكون محسوب (بعد الخصم لو فيه كوبون) — الـ
	# throw بيعمل rollback للطلب كله
	_check_wallet_balance(doc)
	if coupon:
		# الطلب ما بيتسلمش (submit) عادي زي ما ERPNext متوقع، فعدّاد
		# الاستخدام لازم نزوده يدوي هنا بدل ما نستنى on_submit
		increment_usage(coupon.name)
	if payment_method == BANK_TRANSFER:
		# الويب هوك متاع الإنشاء لسه في الطابور (يطلع بعد الـ commit) وماسك نفس
		# الـ doc، فيطلع بالحالة الجديدة من غير ما نبعته مرة ثانية.
		_set_state(doc, STATE_AWAITING_TRANSFER, notify=False)

	return {"name": doc.name, "status": doc.status, "workflow_state": doc.custom_workflow_state}


@frappe.whitelist()
def update_sales_order(name, customer_id, recipient_name=None, recipient_phone=None,
						delivery_address=None, delivery_date=None, notes=None,
						payment_method=None, items=None, transfer_receipt=None,
						coupon_code=None):
	"""
	تعديل طلب من الزبون وهو لسه "قيد التجهيز" أو "بانتظار تأكيد الحوالة".
	أي حقل مش مبعوت (None) ما يتغيرش. items لو اتبعتت تكون القائمة كاملة بعد
	التعديل وبتستبدل الأصناف الحالية. coupon_code: "" معناها شيل الكوبون
	الحالي، None معناها ما تغيرش.
	POST /api/method/loyalpet.api.orders.update_sales_order
	"""
	doc = _get_editable_order(name, customer_id)
	if payment_method is not None:
		_validate_payment_method(payment_method)

	old_coupon_code = doc.coupon_code

	updates = {
		"custom_recipient_name": recipient_name,
		"custom_recipient_phone": recipient_phone,
		"custom_delivery_address": delivery_address,
		"delivery_date": delivery_date,
		"custom_notes": notes,
		"custom_payment_method": payment_method,
	}
	for field, value in updates.items():
		if value is not None:
			doc.set(field, value)

	is_transfer = doc.custom_payment_method == BANK_TRANSFER
	if is_transfer and (transfer_receipt or not doc.custom_transfer_receipt):
		_set_transfer_receipt(doc, transfer_receipt)
	elif not is_transfer:
		# الملف نفسه يقعد في مرفقات الطلب، بس الطلب ما عادش حوالة
		doc.custom_transfer_receipt = None

	if items is not None:
		doc.set("items", [])
		_set_items(doc, items)

	if coupon_code is not None:
		doc.coupon_code = get_coupon_or_throw(coupon_code).name if coupon_code else None
		if old_coupon_code != doc.coupon_code:
			# ERPNext بيحسب خصم الكوبون "إضافي بس" — لو الكوبون اتشال أو
			# اتغيّر، الخصم القديم بيفضل عالق لو ما صفرناهوش يدوي هنا، وبعدين
			# منطق الـ pricing rule (أثناء save تحت) بيحسب الصح من جديد لو
			# فيه كوبون نشط
			doc.discount_amount = 0
			doc.additional_discount_percentage = 0

	# لو الأصناف اتغيرت والطلب فيه كوبون (قديم أو جديد)، الفحص تحت بيعيد
	# التحقق منه كامل تلقائي بما إنه بيشتغل على item_codes الجديدة
	item_codes = [i.item_code for i in doc.items]
	if doc.coupon_code:
		if has_package_item(item_codes) and old_coupon_code == doc.coupon_code:
			# كوبون موجود من قبل وحاول يضيف باقة -- يترفض برسالة مختلفة عن رسالة الإنشاء
			frappe.throw(_("الطلب فيه كوبون، ما تقدرش تضيف باقة. شيل الكوبون أولاً"))
		coupon = frappe.get_doc("Coupon Code", doc.coupon_code)
		check_coupon_validity(coupon, customer_id, item_codes)

	doc.save(ignore_permissions=True)
	_check_stock(doc)
	# بعد save عشان grand_total الجديد يكون محسوب — الـ throw بيعمل rollback للتعديل كله
	_check_wallet_balance(doc)

	if old_coupon_code != doc.coupon_code:
		if old_coupon_code:
			decrement_usage(old_coupon_code)
		if doc.coupon_code:
			increment_usage(doc.coupon_code)

	# التنقل بين الحالتين حسب طريقة الدفع — آخر خطوة، بعد ما كل الفحوصات عدّت
	new_state = STATE_AWAITING_TRANSFER if is_transfer else STATE_PREPARING
	if new_state != doc.custom_workflow_state:
		_set_state(doc, new_state, notify=True)

	return {
		"name": doc.name,
		"status": doc.status,
		"workflow_state": doc.custom_workflow_state,
		"grand_total": doc.grand_total,
		"items": [
			{"item_code": i.item_code, "qty": i.qty, "rate": i.rate, "amount": i.amount}
			for i in doc.items
		],
	}


@frappe.whitelist()
def cancel_sales_order(name, customer_id):
	"""
	إلغاء طلب من الزبون وهو لسه "قيد التجهيز" أو "بانتظار تأكيد الحوالة".
	الطلب ما يتمسحش، يقعد مسجل بحالة "ملغي".
	POST /api/method/loyalpet.api.orders.cancel_sales_order
	"""
	_get_editable_order(name, customer_id, _("لا يمكن إلغاء الطلب بعد بدء تجهيزه"))
	_mark_cancelled(name)
	return {"name": name, "workflow_state": STATE_CANCELLED}


@frappe.whitelist()
def reject_sales_order(name, reason=None):
	"""
	رفض طلب لسه "قيد التجهيز" أو "بانتظار تأكيد الحوالة" (Draft).
	رفض الحوالة لازم يكون معاه سبب، يتكتب في custom_rejection_reason ويوصل للزبون.
	"""
	current_state = frappe.db.get_value("Sales Order", name, "custom_workflow_state")
	if current_state not in EDITABLE_STATES:
		frappe.throw(_("الطلب مش في حالة قيد التجهيز (الحالة الحالية: {0})").format(current_state))
	if current_state == STATE_AWAITING_TRANSFER and not (reason or "").strip():
		frappe.throw(_("اكتب سبب رفض الحوالة"))

	if reason:
		frappe.db.set_value("Sales Order", name, "custom_rejection_reason", reason.strip())
	_mark_cancelled(name)
	return {"name": name, "workflow_state": STATE_CANCELLED}


def _get_editable_order(name, customer_id, locked_message=None):
	"""الطلب لازم يكون تابع للزبون ولسه في حالة قابلة للتعديل (Draft) — غير كده يترفض."""
	customer = frappe.db.get_value("Sales Order", name, "customer")
	if not customer or customer != customer_id:
		frappe.throw(_("الطلب غير موجود"), frappe.DoesNotExistError)

	doc = frappe.get_doc("Sales Order", name)
	# الحالتين معرّفين في الـ Workflow بـ doc_status 0، فالطلب فيهم دايمًا
	# Draft — فحص docstatus هنا احتياط بس. وبعد تأكيد الحوالة الفلوس اتسجلت
	# (Payment Entry)، فأي تعديل في المبلغ ولا إلغاء يحتاج تسوية من الموظف.
	if (doc.custom_workflow_state not in EDITABLE_STATES or doc.docstatus != 0
			or doc.custom_transfer_payment_entry):
		frappe.throw(locked_message or _("لا يمكن تعديل الطلب بعد بدء تجهيزه"))
	return doc


def _validate_payment_method(payment_method):
	if payment_method not in PAYMENT_METHODS:
		frappe.throw(_("طريقة الدفع غير مدعومة"))


def _set_transfer_receipt(doc, file_url):
	"""الإيصال لازم يكون ملف لارافيل رفعه قبل ولسه مش مربوط بمستند ثاني.
	الربط نفسه بالطلب (مرفقات الطلب) بيعمله Frappe تلقائيًا وقت الحفظ
	(attach_files_to_document) لأن الحقل نوعه Attach Image."""
	if not file_url:
		frappe.throw(_("يجب إرفاق صورة إيصال الحوالة"))

	files = frappe.get_all(
		"File", filters={"file_url": file_url}, fields=["attached_to_doctype", "attached_to_name"]
	)
	usable = any(
		not f.attached_to_name or (f.attached_to_doctype == "Sales Order" and f.attached_to_name == doc.name)
		for f in files
	)
	if not usable:
		frappe.throw(_("تعذر العثور على صورة الإيصال، يرجى إعادة رفعها"))

	doc.custom_transfer_receipt = file_url


def _set_items(doc, items):
	items = frappe.parse_json(items) if isinstance(items, str) else items
	if not items:
		frappe.throw(_("يجب أن يحتوي الطلب على صنف واحد على الأقل"))

	for item in items:
		row = {"item_code": item["item_code"], "qty": item["qty"]}
		if item.get("rate"):        # لو مش مبعوت، ما نحطش المفتاح خالص — ERPNext يسعّر بنفسه
			row["rate"] = item["rate"]
		doc.append("items", row)


def _check_stock(doc):
	# صنف سعره صفر (مخزون داخلي أو ناقصه سعر) ما يتباعش من التطبيق — المنتج
	# المجاني من عرض (pricing rule) بس اللي مسموح
	free = [r.item_name or r.item_code for r in doc.items if flt(r.rate) <= 0 and not r.get("is_free_item")]
	if free:
		frappe.throw(_("المنتجات دي ما عندهاش سعر ومش متاحة للطلب: {0}").format("، ".join(free)))

	# import جوه الدالة: stock_sync نفسه بيستورد ثوابت الحالات من هنا
	from loyalpet.events.stock_sync import check_order_stock

	check_order_stock(doc)


def _push_stock_for(doc):
	# الطلب المسودة اتلغى بـ db.set_value (ما بيمرش بـ hooks)، فكميته ترجع متاحة
	from loyalpet.events.stock_sync import on_sales_order_change

	on_sales_order_change(doc, None)


def _check_wallet_balance(doc):
	if doc.custom_payment_method == "wallet" and not has_sufficient_balance(doc.customer, doc.grand_total):
		frappe.throw(_("الرصيد غير كافٍ في المحفظة"))


def _set_state(doc, state, notify):
	"""تغيير الحالة بطلب من الزبون — مباشرة على الداتابيز، لأن الـ Workflow ما
	فيهوش انتقالات بين "قيد التجهيز" و"بانتظار تأكيد الحوالة" (الانتقال الوحيد
	المعرّف هو تأكيد الموظف للحوالة)."""
	frappe.db.set_value("Sales Order", doc.name, "custom_workflow_state", state)
	doc.custom_workflow_state = state
	if notify:
		notify_webhook(doc, SALES_ORDER_WEBHOOK)


def _mark_cancelled(name):
	"""
	محرك الـ Workflow بتاع Frappe مش بيسمح بتعريف انتقال Draft->Cancelled خالص
	(بيرفض حفظ التعريف نفسه)، والـ Draft أصلًا ما ينفعش يتعمله doc.cancel().
	فالتحديث هنا بيحصل مباشرة على الداتابيز بدل ما يمر بـ doc.save()/apply_workflow،
	والطلب بيفضل متسجل بحالة "ملغي" بدل ما يتمسح.
	"""
	coupon_code = frappe.db.get_value("Sales Order", name, "coupon_code")

	frappe.db.set_value("Sales Order", name, "custom_workflow_state", STATE_CANCELLED)
	_push_stock_for(frappe.get_doc("Sales Order", name))
	frappe.db.commit()

	if coupon_code:
		# نفس سبب التعليق فوق -- الطلب ما بيتعملهوش doc.cancel() عادي، فعدّاد
		# استخدام الكوبون لازم نرجعه يدوي هنا
		decrement_usage(coupon_code)

	# db.set_value مش بيمر بـ doc.save() ومش بيفعّل الويب هوك لوحده — لازم نبلّغ
	# Laravel يدويًا بنفس الشكل اللي بيوصلها عادةً لما custom_workflow_state يتغيّر.
	notify_webhook(frappe.get_doc("Sales Order", name), SALES_ORDER_WEBHOOK)
