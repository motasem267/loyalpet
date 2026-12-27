"""
لارافيل بيعتبر أي صنف Maintain Stock مطفية عليه "بلا حد". السكريبت ده بيعرض الأصناف
اللي مطفية عليها، وبيفعّلها للسايب (-STK) تلقائي ولأي أصناف تانية تحددها بالاسم.
الباقات (Product Bundle) ما تتلمسش: ERPNext بيشترط إن الباقة نفسها مش مخزنية.

    bench --site <site> execute loyalpet.setup.ensure_stock_items.run
        -> عرض بس
    bench --site <site> execute loyalpet.setup.ensure_stock_items.run --kwargs "{'fix': 1}"
        -> تفعيل السايب (-STK)
    bench --site <site> execute loyalpet.setup.ensure_stock_items.run --kwargs "{'fix': 1, 'items': ['CODE1', 'CODE2']}"
        -> وكمان الأصناف دي
"""
import frappe


def run(fix=0, items=None):
	fix = frappe.utils.cint(fix)
	extra = set(frappe.parse_json(items) if isinstance(items, str) else (items or []))
	bundles = set(frappe.get_all("Product Bundle", pluck="new_item_code"))

	candidates = [
		i for i in frappe.get_all(
			"Item",
			filters={"is_stock_item": 0, "disabled": 0},
			fields=["name", "item_name", "item_group", "has_variants", "variant_of"],
			order_by="name",
		)
		if i.name not in bundles
	]
	loose = [i for i in candidates if i.name.upper().endswith("-STK")]
	others = [i for i in candidates if not i.name.upper().endswith("-STK")]

	print(f"السايب (-STK) المطفي عليه Maintain Stock: {len(loose)}")
	for i in loose:
		print(f"  {i.name} — {i.item_name}")
	print(f"\nأصناف تانية مطفي عليها (راجعها، ممكن فيها خدمات): {len(others)}")
	for i in others:
		kind = " [قالب]" if i.has_variants else (f" [نوع من {i.variant_of}]" if i.variant_of else "")
		print(f"  {i.name} — {i.item_name} ({i.item_group}){kind}")

	if not fix:
		print("\nعرض بس — ما اتغيّرش شي")
		return

	targets = [i.name for i in loose] + sorted(extra - {i.name for i in loose})
	done, failed = [], []
	for name in targets:
		frappe.db.savepoint("ensure_stock")
		try:
			doc = frappe.get_doc("Item", name)
			doc.is_stock_item = 1
			doc.save()
			done.append(name)
		except Exception as e:
			frappe.db.rollback(save_point="ensure_stock")
			frappe.local.message_log = []
			failed.append(f"{name}: {frappe.utils.strip_html(str(e))[:200]}")

	print(f"\nاتفعّل ({len(done)}): {', '.join(done) or '-'}")
	if failed:
		print(f"ما اتفعّلش ({len(failed)}):")
		print("\n".join(failed))
