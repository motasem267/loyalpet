"""
تصليح أخطاء المخزون والأوزان (تحليل نسخة 29/12/2026). كل خطوة لوحدها، وكلها
عرض بس لين تبعت dry_run=0. خد backup قبلها:
    bench --site dashboard.loyalpet.ly backup --with-files

    bench --site <site> execute loyalpet.setup.fix_stock_dec2026.run --kwargs "{'step': 'hide'}"
    ... --kwargs "{'step': 'hide', 'dry_run': 0}"

الترتيب: hide -> weights -> purchases -> weight_purchases -> enable_stock -> reconcile -> disable_negative -> verify
(الفواتير قبل enable_stock: فاتورة 00006 فيها أصناف enable_stock، ولو اتعدّلت بعد تفعيلهم
كمياتها المشتراة تدخل المخزن فوق الجرد)

ملاحظة على enable_stock وweights: ERPNext بيمنع تغيير Maintain Stock على صنف عليه أي
مستند معتمد. الخطوتين دول بيغيّروه مباشرة (db.set_value) بعد ما يتأكدوا من الشرط
اللي المنع موجود عشانه: ما فيش طلبات/أوامر شراء/طلبات مواد مفتوحة على الصنف، ورصيده
صفر لو هيتطفي. كده الأكواد تفضل زي ما هي (التطبيق، الأسعار، الباقات، التاريخ).
"""
import frappe
from frappe.utils import flt, nowdate

W = "Stores - LP"

# 2) و6) الأوزان: الوزن -> (السايب، كمية السايب في الوزن). نفس اتفاقية الكتالوج:
# D005KG=0.5، D01KG=1، D02KG=2، D15KG=شوال ترندلاين 15، Re-D14G=شوال C4 14.
# BI-003 علب جاهزة بالقطعة — مش أوزان، ما تتلمسش.
WEIGHT_BUNDLES = {
	"BI-002-RE-D005KG": ("BI-002-STK", 0.5), "BI-002-RE-D01KG": ("BI-002-STK", 1), "BI-002-RE-20KG": ("BI-002-STK", 20),
	"BI-005-RE-D005KG": ("BI-005-STK", 0.5), "BI-005-RE-D01KG": ("BI-005-STK", 1), "BI-005-RE-20KG": ("BI-005-STK", 20),
	"BI-006-RE-D005KG": ("BI-006-STK", 0.5), "BI-006-RE-D01KG": ("BI-006-STK", 1), "BI-006-RE-D15KG": ("BI-006-STK", 15),
	"BI-001-RE-D005KG": ("BI-001-STK", 0.5), "BI-001-RE-D01KG": ("BI-001-STK", 1),
	"TR-D001-Beef-ADULT-RE-D005KG": ("TR-D001-ADULT-Beef-STK", 0.5),
	"TR-D001-Beef-ADULT-RE-D01KG": ("TR-D001-ADULT-Beef-STK", 1),
	"TR-D001-Beef-ADULT-RE-D15KG": ("TR-D001-ADULT-Beef-STK", 15),
	"c4-ADULT-turkey-RE-D005KG": ("c4-ADULT-turkey-STK", 0.5),
	"c4-ADULT-turkey-RE-D01KG": ("c4-ADULT-turkey-STK", 1),
	"c4-ADULT-turkey-RE-D02KG": ("c4-ADULT-turkey-STK", 2),
	"c4-ADULT-turkey-Re-D14G": ("c4-ADULT-turkey-STK", 14),
}

# سايب ناقص يتعمل (مخزني، بالكيلو، مخفي من التطبيق): الكود -> (الاسم، المجموعة)
LOOSE_TO_CREATE = {
	"BI-001-STK": ("كيكة ليندو بقلينو وكناري - مخزون داخلي", "كيكات"),
	"TR-D001-ADULT-Beef-STK": ("ترندلاين دراي فود - بالغ - لحم بقر - مخزون داخلي", "دراي (طعام جاف)"),
	"c4-ADULT-turkey-STK": ("كلوب 4 باوس دراي فود. - بالغ - ديك رومي - مخزون داخلي", "دراي (طعام جاف)"),
}

# 3) فواتير الشراء
PI_TURN_ON_UPDATE_STOCK = ["ACC-PINV-2026-00032", "ACC-PINV-2026-00038"]
PI_SWAP_TO_LOOSE = {"ACC-PINV-2026-00033": {"DR-NUOVA-RE-D01KG-ADULT-CHICKEN AND CHEESE": "DR-NUOVA-ADULT-CHICKEN AND CHEESE-STK"}}
PI_FIX_QTY = ("ACC-PINV-2026-00006", "EN-001-ADULT-CHICKEN-STK")  # الكمية الحقيقية تتبعت بـ chicken_kg

# 5) مخزون داخلي مطفي عليه Maintain Stock
ENABLE_STOCK_ITEMS = [
	"TR-D001-ADULT-Beef-RE-Color-STK", "TR-D001-ADULT-Chicken-RE-Ster-STK", "TR-D001-ADULT-Chicken-STK",
	"TR-D001-ADULT-Lamp-STK", "TR-D001-KITTEN-Chicken-STK", "GO-MEOW-001-ADULT-CHICKEN-STK",
	"BI-004-STK", "FISH-005-STK", "REC-001-CHICKEN-ADULT",
]


def run(step, dry_run=1, **kwargs):
	steps = {
		"hide": step_hide, "enable_stock": step_enable_stock, "weights": step_weights,
		"purchases": step_purchases, "weight_purchases": step_weight_purchases, "reconcile": step_reconcile,
		"book_balance": step_book_balance,
		"disable_negative": step_disable_negative, "verify": step_verify,
	}
	if step not in steps:
		frappe.throw(f"step لازم يكون واحد من: {', '.join(steps)}")
	dry_run = frappe.utils.cint(dry_run)
	print(f"===== {step} {'(عرض بس — ما يتغيّرش شي)' if dry_run and step != 'verify' else ''} =====")
	steps[step](dry_run, **kwargs)


# ------------------------------------------------------------------ helpers

def _exists(item):
	if not frappe.db.exists("Item", item):
		print(f"  !! الصنف {item} مش موجود — اتخطى")
		return False
	return True


def _bins(item):
	return frappe.get_all("Bin", filters={"item_code": item, "actual_qty": ["!=", 0]}, fields=["warehouse", "actual_qty"])


def _open_docs(item):
	"""المستندات المفتوحة اللي بسببها ERPNext بيمنع تغيير Maintain Stock."""
	found = []
	for child, parent, done_field in (
		("Sales Order Item", "Sales Order", "per_delivered"),
		("Purchase Order Item", "Purchase Order", "per_received"),
		("Material Request Item", "Material Request", "per_ordered"),
	):
		rows = frappe.db.sql(
			f"""select distinct p.name from `tab{child}` c join `tab{parent}` p on p.name = c.parent
			where c.item_code = %s and p.docstatus = 1 and p.status not in ('Closed', 'Completed', 'Stopped')
				and ifnull(p.{done_field}, 0) < 100""",
			item,
		)
		found += [f"{parent} {r[0]}" for r in rows]
	return found


def _set_show_in_app(item, value):
	doc = frappe.get_doc("Item", item)
	doc.custom_show_in_app = value
	doc.save(ignore_permissions=True)


def _valuation_rate(item, warehouse=W):
	rate = flt(frappe.db.get_value("Bin", {"item_code": item, "warehouse": warehouse}, "valuation_rate"))
	if rate > 0:
		return rate
	last = frappe.db.sql(
		"""select pii.base_net_rate / ifnull(nullif(pii.conversion_factor, 0), 1)
		from `tabPurchase Invoice Item` pii join `tabPurchase Invoice` pi on pi.name = pii.parent
		where pii.item_code = %s and pi.docstatus = 1 and pi.is_return = 0
		order by pi.posting_date desc, pi.creation desc limit 1""",
		item,
	)
	return flt(last[0][0]) if last else flt(frappe.db.get_value("Item", item, "valuation_rate"))


def _reconcile(rows, remark):
	"""rows: [(item, warehouse, qty, rate)] — جرد بالكمية النهائية الصح."""
	if not rows:
		return None
	sr = frappe.new_doc("Stock Reconciliation")
	sr.company = frappe.db.get_value("Warehouse", W, "company")
	sr.purpose = "Stock Reconciliation"
	sr.posting_date = nowdate()
	sr.remarks = remark
	for item, warehouse, qty, rate in rows:
		row = {"item_code": item, "warehouse": warehouse, "qty": qty}
		if qty:
			if not rate:
				frappe.throw(f"ما لقيتش سعر تكلفة لـ {item} — ابعته في rates")
			row["valuation_rate"] = rate
		sr.append("items", row)
	sr.insert(ignore_permissions=True)
	sr.submit()
	return sr.name


def _set_stock_flag(item, value):
	frappe.db.set_value("Item", item, "is_stock_item", value)
	frappe.clear_document_cache("Item", item)


def _has_selling_price(item):
	price_list = frappe.db.get_single_value("Selling Settings", "selling_price_list") or "Standard Selling"
	return bool(frappe.db.get_value("Item Price", {"item_code": item, "price_list": price_list, "price_list_rate": [">", 0]})) or (
		flt(frappe.db.get_value("Item", item, "standard_rate")) > 0
	)


# ------------------------------------------------------------------ steps

def step_hide(dry_run, **kw):
	"""السايب (-STK) كله: Show in Mobile App = 0. بيتباع عن طريق أوزانه."""
	targets = frappe.get_all("Item", filters={"name": ["like", "%-STK"], "custom_show_in_app": 1, "disabled": 0}, pluck="name")
	print(f"يتخفوا من التطبيق ({len(targets)}):")
	for item in targets:
		print(f"  {item}")
		if not dry_run:
			_set_show_in_app(item, 0)


def step_enable_stock(dry_run, items=None, counts=None, rates=None, **kw):
	"""Maintain Stock على السايب المطفي عليه، بنفس الكود، وبعدين جرد بالرصيد الحقيقي.
	counts: {"ITEM": كمية في Stores - LP}، rates (اختياري): {"ITEM": سعر تكلفة}"""
	counts, rates = counts or {}, rates or {}
	items = items or ENABLE_STOCK_ITEMS
	ready, rows = [], []
	for item in items:
		if not _exists(item):
			continue
		if frappe.db.get_value("Item", item, "is_stock_item"):
			print(f"  {item}: مخزني من قبل")
			continue
		if frappe.db.exists("Product Bundle", {"new_item_code": item}):
			print(f"  !! {item}: هذا باقة — ما ينفعش يكون مخزني، اتخطى")
			continue
		blockers = _open_docs(item)
		if blockers:
			print(f"  !! {item}: عليه مستندات مفتوحة، اقفلها الأول: {', '.join(blockers)}")
			continue
		qty = flt(counts.get(item, 0))
		rate = flt(rates.get(item)) or _valuation_rate(item)
		print(f"  {item}: يتفعّل، والرصيد {qty} بتكلفة {rate}{'' if item in counts else '  (ما بعتش كمية — يبدأ صفر)'}")
		ready.append(item)
		if qty:
			rows.append((item, W, qty, rate))
	if not dry_run:
		for item in ready:
			_set_stock_flag(item, 1)
		name = _reconcile(rows, "تفعيل Maintain Stock على السايب وإدخال الرصيد الموجود")
		print(f"اتفعّل {len(ready)} صنف" + (f"، والجرد {name}" if name else ""))


def _create_loose(code):
	name, group = LOOSE_TO_CREATE[code]
	company = frappe.db.get_value("Warehouse", W, "company")
	frappe.get_doc({
		"doctype": "Item",
		"item_code": code,
		"item_name": name,
		"item_group": group,
		"stock_uom": "Kg",
		"is_stock_item": 1,
		"custom_show_in_app": 0,
		"item_defaults": [{"company": company, "default_warehouse": W}],
	}).insert(ignore_permissions=True)


def step_weights(dry_run, **kw):
	"""كل وزن: رصيده يتصفّر، Maintain Stock تتطفي، يتعمله Product Bundle على السايب
	(داخلي: يطلع في التطبيق مطفي على الباقة)، ويظهر في التطبيق كمنتج. السايب الناقص
	(LOOSE_TO_CREATE) يتعمل الأول."""
	to_create = [c for c in LOOSE_TO_CREATE if not frappe.db.exists("Item", c)]
	for code in to_create:
		print(f"  سايب جديد يتعمل: {code} — {LOOSE_TO_CREATE[code][0]} (مخزني، كيلو، مخفي)")
		if not dry_run:
			_create_loose(code)

	zero_rows, plan = [], []
	for weight, (loose, qty) in WEIGHT_BUNDLES.items():
		if not _exists(weight):
			continue
		new_loose = loose in to_create
		if not new_loose and not _exists(loose):
			continue
		if not new_loose and not frappe.db.get_value("Item", loose, "is_stock_item"):
			print(f"  !! {loose} مش مخزني — فعّله (enable_stock) وبعدين شغّل weights تاني")
			continue
		blockers = _open_docs(weight) if frappe.db.get_value("Item", weight, "is_stock_item") else []
		if blockers:
			print(f"  !! {weight}: عليه مستندات مفتوحة، اقفلها الأول: {', '.join(blockers)}")
			continue
		for b in _bins(weight):
			zero_rows.append((weight, b.warehouse, 0, 0))
			print(f"  {weight}: رصيده {b.actual_qty} في {b.warehouse} -> يتصفّر")
		price = "" if _has_selling_price(weight) else "  !! ما عندوش سعر بيع — حطله سعر وإلا الطلب يترفض"
		print(f"  {weight} = {qty} × {loose}{price}")
		plan.append((weight, loose, qty))
	if dry_run:
		return

	_reconcile(zero_rows, "تصفير أرصدة الأوزان قبل تحويلها Product Bundle")
	for weight, loose, qty in plan:
		_set_stock_flag(weight, 0)
		name = frappe.db.get_value("Product Bundle", {"new_item_code": weight})
		bundle = frappe.get_doc("Product Bundle", name) if name else frappe.new_doc("Product Bundle")
		bundle.new_item_code = weight
		bundle.custom_show_in_app = 0
		bundle.set("items", [{"item_code": loose, "qty": qty}])
		bundle.save(ignore_permissions=True)
		_set_show_in_app(weight, 1)
		if frappe.db.get_value("Item", loose, "custom_show_in_app"):
			_set_show_in_app(loose, 0)
	print(f"اتحوّل {len(plan)} وزن")


def step_purchases(dry_run, chicken_kg=None, **kw):
	"""الفواتير تتلغى وتتعدّل (بنفس التاريخ) عن طريق loyalpet.api.invoice_edit:
	Update Stock يتفعّل، والوزن يتبدّل بالسايب، وكمية الدجاج تتصلّح لو بعتها."""
	from loyalpet.api.invoice_edit import cancel_and_amend

	jobs = [(n, "update_stock", None) for n in PI_TURN_ON_UPDATE_STOCK]
	jobs += [(n, "swap", m) for n, m in PI_SWAP_TO_LOOSE.items()]
	if chicken_kg is None:
		print(f"  {PI_FIX_QTY[0]}: اتخطى — ابعت الكمية الحقيقية بالكيلو: 'chicken_kg': 75")
	else:
		jobs.append((PI_FIX_QTY[0], "qty", flt(chicken_kg)))

	for name, kind, arg in jobs:
		if frappe.db.get_value("Purchase Invoice", name, "docstatus") != 1:
			print(f"  {name}: مش معتمدة (أو اتعدّلت قبل كده) — اتخطى")
			continue
		pi = frappe.get_doc("Purchase Invoice", name)
		if kind == "swap":
			action = f"تبديل {list(arg)} بالسايب + Update Stock"
		elif kind == "qty":
			action = f"كمية {PI_FIX_QTY[1]} -> {arg} كجم + Update Stock"
		else:
			action = "تفعيل Update Stock"
		print(f"  {name} ({pi.supplier}, {pi.posting_date}): {action}")
		for r in pi.items:
			print(f"      {r.item_code}: {r.qty} {r.uom} × {r.rate} = {r.amount}")
		if dry_run:
			continue

		new = frappe.get_doc("Purchase Invoice", cancel_and_amend("Purchase Invoice", name))
		new.update_stock = 1
		new.set_warehouse = new.set_warehouse or W
		for row in new.items:
			if kind == "swap" and row.item_code in arg:
				_swap_row_to_loose(row, arg[row.item_code])
			if kind == "qty" and row.item_code == PI_FIX_QTY[1]:
				_set_row_stock_qty(row, arg)
			row.warehouse = row.warehouse or W
		new.save(ignore_permissions=True)
		new.submit()
		print(f"      -> {new.name}")


def _weight_loose(item):
	"""(السايب، كمية السايب في الوحدة) لو الصنف وزن = Product Bundle بمكوّن سايب واحد."""
	bundle = frappe.db.get_value("Product Bundle", {"new_item_code": item})
	if not bundle:
		return None
	rows = frappe.get_all("Product Bundle Item", filters={"parent": bundle}, fields=["item_code", "qty"])
	if len(rows) != 1 or not frappe.get_cached_value("Item", rows[0].item_code, "is_stock_item"):
		return None
	return rows[0].item_code, flt(rows[0].qty)


def step_weight_purchases(dry_run, invoices=None, **kw):
	"""فواتير شراء معتمدة انشرى فيها الوزن (Product Bundle: نص كيلو، كيلو...) بدل السايب.
	ما بنعتمدش على شكل الكود: "-RE-" في الكتالوج بتفصل الخصائص (RE-Ster، RE-Color) وفيه
	أكياس مقفولة بالقطعة كودها فيه D02KG. الوزن يتبدّل
	بسايبه، والكمية = عدد الوحدات × كمية السايب في الوزن (من الـ Product Bundle)، بنفس
	المبلغ ومع Update Stock. شغّلها بعد weights عشان الأوزان تكون بقت Bundles.
	invoices (اختياري): تصلّح الفواتير دي بس."""
	from loyalpet.api.invoice_edit import cancel_and_amend

	lines = frappe.db.sql(
		"""select pi.name, pi.posting_date, pi.supplier, pii.item_code, pii.qty, pii.uom, pii.stock_qty, pii.amount
		from `tabPurchase Invoice` pi join `tabPurchase Invoice Item` pii on pii.parent = pi.name
		where pi.docstatus = 1 and pi.is_return = 0
			and pii.item_code in (select new_item_code from `tabProduct Bundle`)
		order by pi.posting_date, pi.name""",
		as_dict=True,
	)
	by_invoice, unresolved = {}, []
	for l in lines:
		mapping = _weight_loose(l.item_code)
		if mapping:
			by_invoice.setdefault(l.name, []).append((l, mapping))
		else:
			unresolved.append(l)

	print(f"فواتير فيها أوزان ممكن تتصلّح ({len(by_invoice)}):")
	for name, rows in by_invoice.items():
		l0 = rows[0][0]
		print(f"  {name} ({l0.supplier}, {l0.posting_date})")
		for l, (loose, per_unit) in rows:
			print(f"      {l.item_code}: {l.qty} {l.uom} -> {loose}: {flt(l.stock_qty) * per_unit} كجم (المبلغ {l.amount})")
	if unresolved:
		print(f"\nما تتصلّحش تلقائي ({len(unresolved)}) — الوزن مش Bundle على سايب واحد، صلّحها يدوي أو اعمله Bundle الأول:")
		for l in unresolved:
			print(f"  {l.name}: {l.item_code} {l.qty} {l.uom}")

	targets = [n for n in by_invoice if not invoices or n in invoices]
	if dry_run:
		return
	for name in targets:
		if frappe.db.get_value("Purchase Invoice", name, "docstatus") != 1:
			continue
		new = frappe.get_doc("Purchase Invoice", cancel_and_amend("Purchase Invoice", name))
		new.update_stock = 1
		new.set_warehouse = new.set_warehouse or W
		for row in new.items:
			mapping = _weight_loose(row.item_code)
			if mapping:
				_swap_row_to_loose(row, mapping[0])
			row.warehouse = row.warehouse or W
		new.save(ignore_permissions=True)
		new.submit()
		print(f"  {name} -> {new.name}")


def _set_row_stock_qty(row, stock_qty):
	"""نفس المبلغ المدفوع، الكمية بوحدة المخزن تتصلّح والسعر يتحسب منها."""
	amount = flt(row.amount)
	row.uom = frappe.db.get_value("Item", row.item_code, "stock_uom")
	row.conversion_factor = 1
	row.qty = row.received_qty = row.stock_qty = stock_qty
	row.rate = amount / stock_qty if stock_qty else 0


def _swap_row_to_loose(row, loose):
	bundle = frappe.db.get_value("Product Bundle", {"new_item_code": row.item_code})
	per_unit = flt(frappe.db.get_value("Product Bundle Item", {"parent": bundle, "item_code": loose}, "qty")) if bundle else 0
	if not per_unit:
		frappe.throw(f"{row.item_code}: ما لقيتش كم من {loose} في الوزن (Product Bundle) — صلّحها يدوي")
	stock_qty = flt(row.stock_qty or row.qty) * per_unit
	row.item_code = loose
	for field in ("item_name", "description"):
		row.set(field, frappe.db.get_value("Item", loose, "item_name"))
	_set_row_stock_qty(row, stock_qty)


def step_reconcile(dry_run, counts=None, rates=None, **kw):
	"""جرد بالكمية الحقيقية في Stores - LP: counts = {"ITEM": كمية}. لو ما بعتش counts
	يعرض الأرصدة السالبة اللي محتاجة جرد."""
	counts, rates = counts or {}, rates or {}
	negatives = frappe.get_all("Bin", filters={"actual_qty": ["<", 0]}, fields=["item_code", "warehouse", "actual_qty"])
	print("الأرصدة السالبة حالياً:")
	for b in negatives:
		print(f"  {b.item_code} ({b.warehouse}): {b.actual_qty}{'' if b.item_code in counts else '  <- ما بعتش كمية'}")
	rows = []
	for item, qty in counts.items():
		if not _exists(item):
			continue
		if not frappe.db.get_value("Item", item, "is_stock_item"):
			print(f"  !! {item} مش مخزني — اتخطى")
			continue
		rate = flt(rates.get(item)) or _valuation_rate(item)
		current = flt(frappe.db.get_value("Bin", {"item_code": item, "warehouse": W}, "actual_qty"))
		print(f"  جرد {item}: {current} -> {flt(qty)} بتكلفة {rate}")
		rows.append((item, W, flt(qty), rate))
	if not dry_run and rows:
		print("الجرد:", _reconcile(rows, "جرد بالكمية الحقيقية في المخزن"))


def _sum(sql, item):
	return flt(frappe.db.sql(sql, {"item": item})[0][0])


def book_balance(item):
	"""المشترى - المباع (بروحه أو جوه أوزانه) من الفواتير المعتمدة. الأصناف اللي كانت
	مش مخزنية ما لهاش رصيد في Bin، فده أقرب رقم موجود في البيانات للكمية الفعلية."""
	bought = _sum("""select sum(pii.stock_qty) from `tabPurchase Invoice Item` pii
		join `tabPurchase Invoice` pi on pi.name = pii.parent
		where pi.docstatus = 1 and pii.item_code = %(item)s""", item)  # المرتجع كميته بالسالب
	sold = _sum("""select sum(sii.stock_qty) from `tabSales Invoice Item` sii
		join `tabSales Invoice` si on si.name = sii.parent
		where si.docstatus = 1 and sii.item_code = %(item)s""", item)
	sold += _sum("""select sum(pk.qty) from `tabPacked Item` pk join `tabSales Invoice` si on si.name = pk.parent
		where pk.parenttype = 'Sales Invoice' and si.docstatus = 1 and pk.item_code = %(item)s""", item)
	return bought, sold


def step_book_balance(dry_run, items=None, rates=None, **kw):
	"""يحط رصيد أصناف enable_stock بالرصيد المحسوب (المشترى - المباع لين دلوقتي) بدل
	الجرد الفعلي. صنف رصيده المحسوب سالب أو صفر ما يتلمسش."""
	rates = rates or {}
	rows = []
	print(f"{'الصنف':42} {'انشرى':>8} {'تباع':>8} {'المحسوب':>8} {'الحالي':>8}")
	for item in items or ENABLE_STOCK_ITEMS:
		if not _exists(item):
			continue
		if not frappe.db.get_value("Item", item, "is_stock_item"):
			print(f"  !! {item} مش مخزني — شغّل enable_stock الأول")
			continue
		bought, sold = book_balance(item)
		qty = round(bought - sold, 3)
		current = flt(frappe.db.get_value("Bin", {"item_code": item, "warehouse": W}, "actual_qty"))
		note = "" if qty > 0 else "  <- ما يتلمسش"
		print(f"{item:42} {bought:8.2f} {sold:8.2f} {qty:8.2f} {current:8.2f}{note}")
		if qty > 0 and abs(qty - current) > 1e-9:
			rows.append((item, W, qty, flt(rates.get(item)) or _valuation_rate(item)))
	if not dry_run and rows:
		print("الجرد:", _reconcile(rows, "رصيد محسوب (المشترى - المباع) لأصناف كانت مش مخزنية"))


def step_disable_negative(dry_run, **kw):
	negatives = frappe.db.count("Bin", {"actual_qty": ["<", 0]})
	if negatives:
		print(f"  !! لسه فيه {negatives} رصيد سالب — صلّحهم بـ reconcile الأول")
		return
	print("  Allow Negative Stock يتطفي")
	if not dry_run:
		ss = frappe.get_doc("Stock Settings")
		ss.allow_negative_stock = 0
		ss.save(ignore_permissions=True)


def step_verify(dry_run, **kw):
	checks = {
		"مخزون داخلي ظاهر في التطبيق": frappe.db.sql_list(
			"select name from tabItem where name like '%%-STK' and custom_show_in_app = 1 and disabled = 0"),
		"أرصدة سالبة": [f"{b[0]} ({b[1]}): {b[2]}" for b in frappe.db.sql(
			"select item_code, warehouse, actual_qty from tabBin where actual_qty < 0")],
		# BI-003 علب بالقطعة مش أوزان، فالفحص على قائمة الأوزان نفسها مش على شكل الكود
		"أوزان مش Product Bundle": [
			w for w in WEIGHT_BUNDLES
			if frappe.db.exists("Item", w) and not frappe.db.exists("Product Bundle", {"new_item_code": w})],
		# فواتير الخدمات (من غير أصناف مخزنية) من غير Update Stock عادي
		"فواتير شراء معتمدة فيها أصناف مخزنية من غير Update Stock": _pi_without_stock(exclude_enabled=True),
		"أوزان (باقات) ظاهرة في التطبيق كعروض": frappe.db.sql_list(
			"""select pb.new_item_code from `tabProduct Bundle` pb
			where pb.custom_show_in_app = 1 and pb.new_item_code like '%%-RE-%%'"""),
		"أصناف ظاهرة في التطبيق من غير سعر": [
			i for i in frappe.get_all("Item", filters={"custom_show_in_app": 1, "disabled": 0, "has_variants": 0}, pluck="name")
			if not _has_selling_price(i)],
	}
	for title, rows in checks.items():
		print(f"{'OK ' if not rows else '!! '}{title}: {len(rows)}")
		for r in rows[:50]:
			print(f"     {r}")
	expected = sorted(set(_pi_without_stock()) - set(checks["فواتير شراء معتمدة فيها أصناف مخزنية من غير Update Stock"]))
	if expected:
		print(f"ملاحظة: {len(expected)} فاتورة شراء قديمة لأصناف enable_stock من غير Update Stock — متوقعة: "
			"كميتها دخلت بالجرد، ما تعدّلهاش وإلا الكمية تتحسب مرتين")
		for r in expected:
			print(f"     {r}")
	print("Allow Negative Stock:", frappe.db.get_single_value("Stock Settings", "allow_negative_stock"))


def _pi_without_stock(exclude_enabled=False):
	exclude = ENABLE_STOCK_ITEMS if exclude_enabled else []
	return frappe.db.sql_list(
		"""select distinct pi.name from `tabPurchase Invoice` pi
		join `tabPurchase Invoice Item` pii on pii.parent = pi.name
		join tabItem it on it.name = pii.item_code and it.is_stock_item = 1
		where pi.docstatus = 1 and pi.update_stock = 0 and ifnull(pii.purchase_receipt, '') = ''
			and pii.item_code not in %(exclude)s""",
		{"exclude": tuple(exclude) or ("",)},
	)
