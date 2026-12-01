frappe.listview_settings["Sales Order"] = frappe.listview_settings["Sales Order"] || {};

const erpnext_sales_order_onload = frappe.listview_settings["Sales Order"].onload;

// نفس الحالات المعرّفة في الـ Workflow (hooks.py -> fixtures -> Workflow State)
const LOYALPET_ORDER_STATES = [
	"قيد المراجعة",
	"بانتظار تأكيد الحوالة",
	"قيد التوصيل",
	"تم الاستلام",
	"مكتملة",
	"خطأ في عملية الدفع",
	"تعذر الاستلام",
	"ملغي",
];

Object.assign(frappe.listview_settings["Sales Order"], {
	onload(listview) {
		if (erpnext_sales_order_onload) {
			erpnext_sales_order_onload(listview);
		}

		LOYALPET_ORDER_STATES.forEach((state) => {
			listview.page.add_inner_button(__(state), () => {
				listview.filter_area.clear(false).then(() => {
					listview.filter_area.add([["Sales Order", "custom_workflow_state", "=", state]]);
				});
			}, __("الحالة"));
		});
	},
});
