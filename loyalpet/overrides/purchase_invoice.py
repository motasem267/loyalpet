from erpnext.accounts.doctype.purchase_invoice.purchase_invoice import PurchaseInvoice


class CustomPurchaseInvoice(PurchaseInvoice):
	def update_stock_ledger(self, allow_negative_stock=False, via_landed_cost_voucher=False):
		# تعديل فاتورة بعد ما البضاعة اتباعت (loyalpet.api.invoice_edit): إلغاؤها
		# أو تقليل كميتها في النسخة المعدّلة بيخلي المبيعات اللي بعدها بالسالب،
		# فنسمح بالسالب للفاتورة دي بس بدل ما نفتحه للمنظومة كلها من إعدادات المخزون.
		if self.flags.get("loyalpet_invoice_edit") or self.amended_from:
			allow_negative_stock = True
		return super().update_stock_ledger(
			allow_negative_stock=allow_negative_stock, via_landed_cost_voucher=via_landed_cost_voucher
		)
