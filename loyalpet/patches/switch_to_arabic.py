"""
تحويل المنظومة كاملة للعربي: لغة النظام وكل المستخدمين = ar، وده بيقلب الواجهة
تلقائي من اليمين لليسار (السايدبار يمين). الترجمات نفسها في loyalpet/translations/ar.csv.

وكمان يمسح صفحات السايدبار القديمة اللي اتغيّر اسمها أو اتلغت (الملف لوحده
ما يمسحهاش من الداتابيز).
"""
import frappe

OBSOLETE_WORKSPACES = ("LoyalPet", "ديليفري", "المخزون", "المبيعات")


def execute():
	frappe.db.set_single_value("System Settings", "language", "ar")

	frappe.db.sql("update `tabUser` set language = 'ar' where user_type = 'System User'")

	for name in OBSOLETE_WORKSPACES:
		if frappe.db.exists("Workspace", name):
			frappe.delete_doc("Workspace", name, force=1, ignore_permissions=True)

	frappe.clear_cache()
