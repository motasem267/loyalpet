import frappe
from frappe import _
from frappe.utils import flt, getdate, nowdate
from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account
from erpnext.accounts.utils import get_balance_on

ALLOWED_ROLES = ("System Manager", "Accounts Manager", "Purchase Manager")


def _check_permission():
	if not set(ALLOWED_ROLES) & set(frappe.get_roles()):
		frappe.throw(_("مالكش صلاحية تشوف حسابات الموردين"), frappe.PermissionError)


@frappe.whitelist()
def get_supplier_ledger(supplier):
	_check_permission()
	if not supplier:
		frappe.throw(_("اختار مورد"))

	today = getdate(nowdate())
	invoices = frappe.get_all(
		"Purchase Invoice",
		filters={"supplier": supplier, "docstatus": 1},
		fields=["name", "bill_no", "posting_date", "due_date", "grand_total", "outstanding_amount", "is_return"],
		order_by="posting_date desc, creation desc",
	)
	for inv in invoices:
		inv["paid_amount"] = 0 if inv.is_return else flt(inv.grand_total) - flt(inv.outstanding_amount)
		inv["state"] = _invoice_state(inv, today)

	payments = frappe.db.sql(
		"""
		select
			pe.name, pe.posting_date, pe.payment_type, pe.paid_amount, pe.received_amount,
			pe.mode_of_payment, pe.reference_no, pe.unallocated_amount,
			group_concat(distinct per.reference_name separator '، ') as against_invoices
		from `tabPayment Entry` pe
		left join `tabPayment Entry Reference` per
			on per.parent = pe.name and per.reference_doctype = 'Purchase Invoice'
		where pe.docstatus = 1 and pe.party_type = 'Supplier' and pe.party = %(supplier)s
		group by pe.name
		order by pe.posting_date desc, pe.creation desc
		""",
		{"supplier": supplier},
		as_dict=True,
	)

	bills = [i for i in invoices if not i.is_return]
	paid_out = sum(flt(p.paid_amount) for p in payments if p.payment_type == "Pay")
	refunded = sum(flt(p.received_amount) for p in payments if p.payment_type == "Receive")
	states = [i.state for i in invoices]

	return {
		"supplier": frappe.db.get_value(
			"Supplier", supplier, ["supplier_name", "supplier_group", "mobile_no"], as_dict=True
		),
		"invoices": invoices,
		"payments": payments,
		"totals": {
			"invoices_total": sum(flt(i.grand_total) for i in bills),
			"invoices_count": len(bills),
			"returns_total": sum(abs(flt(i.grand_total)) for i in invoices if i.is_return),
			"paid_total": paid_out - refunded,
			"payments_count": len(payments),
			"unallocated_total": sum(flt(p.unallocated_amount) for p in payments if p.payment_type == "Pay"),
			# من دفتر الحسابات مباشرة: بيحسب المرتجعات والدفعات غير الموزعة وأي قيد يومية
			"balance": -flt(get_balance_on(party_type="Supplier", party=supplier)),
			"counts": {s: states.count(s) for s in ("paid", "partly", "unpaid", "overdue", "return")},
		},
	}


def _invoice_state(inv, today):
	if inv.is_return:
		return "return"
	if flt(inv.outstanding_amount) <= 0.005:
		return "paid"
	if inv.due_date and getdate(inv.due_date) < today:
		return "overdue"
	if flt(inv.paid_amount) > 0:
		return "partly"
	return "unpaid"


@frappe.whitelist()
def pay_installment(supplier, invoice, amount, mode_of_payment=None, posting_date=None, reference_no=None):
	_check_permission()

	amount = flt(amount)
	if amount <= 0:
		frappe.throw(_("المبلغ لازم يكون أكبر من صفر"))

	pi = frappe.get_doc("Purchase Invoice", invoice)
	if pi.supplier != supplier:
		frappe.throw(_("الفاتورة دي مش لهذا المورد"))
	if pi.docstatus != 1:
		frappe.throw(_("الفاتورة لازم تكون مؤكدة"))
	if amount > flt(pi.outstanding_amount) + 0.005:
		frappe.throw(
			_("المبلغ أكبر من الدين المتبقي على الفاتورة ({0})").format(
				frappe.utils.fmt_money(pi.outstanding_amount, currency=pi.currency)
			)
		)

	pe = get_payment_entry("Purchase Invoice", invoice, party_amount=amount)

	if mode_of_payment:
		pe.mode_of_payment = mode_of_payment
		bank = get_bank_cash_account(mode_of_payment, pe.company)
		# payment_type = "Pay": paid_from هو الكاش/البنك اللي الفلوس خارجة منه،
		# paid_to يفضل حساب الدائنين (Creditors) بتاع المورد زي ما حطه get_payment_entry
		pe.paid_from = bank["account"]
		if bank.get("account_currency"):
			pe.paid_from_account_currency = bank["account_currency"]

	if posting_date:
		pe.posting_date = posting_date
	if reference_no:
		pe.reference_no = reference_no
		pe.reference_date = pe.posting_date

	pe.flags.ignore_permissions = True
	pe.insert()
	pe.submit()

	return {"payment_entry": pe.name}
