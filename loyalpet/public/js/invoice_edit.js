["Purchase Invoice", "Sales Invoice"].forEach((doctype) => {
	frappe.ui.form.on(doctype, {
		refresh(frm) {
			if (frm.doc.docstatus !== 1 || !frm.perm[0] || !frm.perm[0].cancel) return;

			frm.add_custom_button(__("تعديل الفاتورة"), () => {
				frappe.confirm(
					__(
						"سيتم إلغاء الفاتورة وإنشاء نسخة جديدة منها بنفس التاريخ لتعدّلها. الكميات والحسابات ترجع كما كانت قبل الفاتورة، ثم تُسجَّل من جديد عند اعتماد النسخة الجديدة. هل تريد المتابعة؟"
					),
					() => {
						frappe.call({
							method: "loyalpet.api.invoice_edit.cancel_and_amend",
							args: { doctype: frm.doc.doctype, name: frm.doc.name },
							freeze: true,
							freeze_message: __("جاري تجهيز النسخة الجديدة..."),
							callback(r) {
								if (r.message) {
									frappe.show_alert({
										message: __("عدّل الفاتورة ثم اضغط اعتماد"),
										indicator: "blue",
									});
									frappe.set_route("Form", frm.doc.doctype, r.message);
								}
							},
						});
					}
				);
			});
		},
	});
});
