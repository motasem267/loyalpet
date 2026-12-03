import frappe
from frappe import _
from frappe.utils import flt
from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account

ALLOWED_ROLES = ("System Manager", "Accounts Manager", "Purchase Manager")


def _check_permission():
	if not set(ALLOWED_ROLES) & set(frappe.get_roles()):
		frappe.throw(_("مالكش صلاحية تشوف حسابات الموردين"), frappe.PermissionError)


@frappe.whitelist()
def get_supplier_ledger(supplier):
	_check_permission()
	if not supplier:
		frappe.throw(_("اختار مورد"))

	invoices = frappe.get_all(
		"Purchase Invoice",
		filters={"supplier": supplier, "docstatus": 1, "outstanding_amount": [">", 0]},
		fields=["name", "posting_date", "grand_total", "outstanding_amount", "currency"],
		order_by="posting_date asc",
	)
	for inv in invoices:
		inv["paid_amount"] = flt(inv["grand_total"]) - flt(inv["outstanding_amount"])

	payments = frappe.db.sql(
		"""
		select
			pe.name, pe.posting_date, pe.paid_amount, pe.mode_of_payment, pe.reference_no,
			group_concat(distinct per.reference_name separator ', ') as against_invoices
		from `tabPayment Entry` pe
		left join `tabPayment Entry Reference` per
			on per.parent = pe.name and per.reference_doctype = 'Purchase Invoice'
		where pe.docstatus = 1 and pe.party_type = 'Supplier' and pe.party = %(supplier)s
		group by pe.name
		order by pe.posting_date desc, pe.creation desc
		limit 200
		""",
		{"supplier": supplier},
		as_dict=True,
	)

	total_invoices = sum(flt(i["grand_total"]) for i in invoices)
	total_paid = sum(flt(i["paid_amount"]) for i in invoices)
	total_remaining = sum(flt(i["outstanding_amount"]) for i in invoices)

	return {
		"invoices": invoices,
		"payments": payments,
		"totals": {
			"total_invoices": total_invoices,
			"total_paid": total_paid,
			"total_remaining": total_remaining,
		},
	}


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
