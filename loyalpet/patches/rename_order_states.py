"""
تغيير اسم حالتين في الطلبات: "قيد المراجعة" -> "قيد التجهيز"، و"تم الاستلام" -> "تم التسليم".
تعريف الـ Workflow الجديد بيتسحب من fixtures بعد الباتش ده، فهنا بس نحدّث الطلبات
الموجودة (وإجراءات الـ Workflow المعلقة) عشان ما تفضلش على حالة مش موجودة.
"""
import frappe

RENAMES = {
	"قيد المراجعة": "قيد التجهيز",
	"تم الاستلام": "تم التسليم",
}


def execute():
	for old, new in RENAMES.items():
		frappe.db.sql(
			"update `tabSales Order` set custom_workflow_state = %s where custom_workflow_state = %s",
			(new, old),
		)
		frappe.db.sql(
			"update `tabWorkflow Action` set workflow_state = %s "
			"where workflow_state = %s and reference_doctype = 'Sales Order'",
			(new, old),
		)
