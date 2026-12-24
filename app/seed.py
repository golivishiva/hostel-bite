from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.config import settings
from app.models import (
    Category,
    Order,
    OrderItem,
    OrderStatusLog,
    Payment,
    Product,
    StoreSettings,
    User,
)
from app.security import generate_razorpay_signature, hash_password


def seed_database(db: Session) -> None:
    if not db.get(StoreSettings, 1):
        db.add(StoreSettings(id=1))
        db.commit()

    if db.query(User).count() == 0:
        admin = User(
            name=settings.admin_name,
            phone=settings.admin_phone,
            email=settings.admin_email,
            password_hash=hash_password(settings.admin_password),
            role="admin",
            hostel_block="Main Counter",
            room_number="Shop 1",
        )
        rider1 = User(
            name="Ravi Kumar",
            phone="8888888888",
            email="ravi@hostelbite.in",
            password_hash=hash_password("delivery123"),
            role="delivery",
            hostel_block="Boys Hostel",
            room_number="Ground",
        )
        rider2 = User(
            name="Arjun Reddy",
            phone="8888888887",
            email="arjun@hostelbite.in",
            password_hash=hash_password("delivery123"),
            role="delivery",
            hostel_block="Girls & PG Block",
            room_number="Gate 2",
        )
        student1 = User(
            name="Sai Krishna",
            phone="7777777777",
            email="sai@college.edu",
            password_hash=hash_password("student123"),
            role="customer",
            hostel_block="Boys Hostel - B",
            room_number="304",
        )
        student2 = User(
            name="Ananya Rao",
            phone="7777777776",
            email="ananya@college.edu",
            password_hash=hash_password("student123"),
            role="customer",
            hostel_block="Girls Hostel - A",
            room_number="212",
        )
        db.add_all([admin, rider1, rider2, student1, student2])
        db.commit()

    if db.query(Category).count() == 0:
        categories = [
            Category(name="Popcorn & Munchies", slug="popcorn-munchies", icon="🍿", sort_order=1),
            Category(name="Hot Snacks", slug="hot-snacks", icon="🥟", sort_order=2),
            Category(name="Pizzas & Burgers", slug="pizzas-burgers", icon="🍕", sort_order=3),
            Category(name="Maggi & Quick Bites", slug="maggi-bites", icon="🍜", sort_order=4),
            Category(name="Cool Drinks & Shakes", slug="drinks-shakes", icon="🥤", sort_order=5),
            Category(name="Late-Night Combos", slug="combos", icon="🔥", sort_order=6),
        ]
        db.add_all(categories)
        db.commit()

        cat_map = {c.slug: c.id for c in db.query(Category).all()}
        products = [
            # Popcorn & Munchies
            ("popcorn-munchies", "DMart Classic Butter Popcorn", "Hot tub of golden salted butter popcorn, movie-night favorite.", "🍿", "#FF8A00", 4000, 5000, 45, True, True, 4),
            ("popcorn-munchies", "DMart Cheese Burst Popcorn", "Extra cheesy caramel-free crunch in a large sealed tub.", "🧀", "#F59E0B", 5500, 6500, 38, True, True, 4),
            ("popcorn-munchies", "Peri Peri Popcorn Tub", "Spicy African peri-peri tossed fresh popcorn.", "🌶️", "#EF4444", 5000, 6000, 30, True, False, 4),
            ("popcorn-munchies", "Lay's Magic Masala Party Pack", "Family size chips packet (DMart sealed).", "🥔", "#2563EB", 3500, 4000, 60, True, False, 2),
            ("popcorn-munchies", "Loaded Nachos & Salsa Dip", "Crispy corn nachos served with tangy salsa & cheese dip.", "🌮", "#EA580C", 7500, 9000, 22, True, True, 6),
            ("popcorn-munchies", "Kurkure Puffcorn & Bingo Combo", "Two late-night crunch packs together at hostel price.", "🥨", "#D97706", 4500, 5500, 40, True, False, 2),
            # Hot Snacks
            ("hot-snacks", "Crispy Aloo Samosa (2 pcs)", "Piping hot bakery samosas with mint & tamarind chutney.", "🥟", "#D97706", 3000, 4000, 50, True, True, 6),
            ("hot-snacks", "Bakery Egg Puff", "Flaky golden puff stuffed with spiced masala egg.", "🥐", "#B45309", 3500, 4000, 35, False, True, 5),
            ("hot-snacks", "Spicy Paneer Puff", "Crispy puff filled with tangy paneer masala.", "🧈", "#EA580C", 4000, 5000, 28, True, False, 5),
            ("hot-snacks", "Mirchi Bajji Plate (4 pcs)", "Classic Telugu street-style hot stuffed bajji with onions.", "🌶️", "#DC2626", 4000, 5000, 26, True, True, 8),
            ("hot-snacks", "Punugulu with Ginger Chutney", "Fresh evening special crispy punugulu bowl (10 pcs).", "🧆", "#F97316", 4500, 5500, 32, True, True, 8),
            ("hot-snacks", "Warm Bun Maska & Irani Chai", "Soft sweet bun loaded with Amul butter + flask chai.", "☕", "#92400E", 5000, 6000, 24, True, False, 7),
            # Pizzas & Burgers
            ("pizzas-burgers", "Classic Margherita Pizza (7\")", "Freshly baked crust, herb tomato sauce & mozzarella pull.", "🍕", "#E11D48", 11900, 14900, 18, True, True, 14),
            ("pizzas-burgers", "Tandoori Paneer Tikka Pizza", "Smoky paneer cubes, capsicum, onion & loaded cheese.", "🍕", "#FF5200", 16900, 19900, 15, True, True, 15),
            ("pizzas-burgers", "Cheese Corn Delight Pizza", "Sweet corn, oregano, chili flakes & double mozzarella.", "🌽", "#F59E0B", 13900, 16900, 20, True, False, 14),
            ("pizzas-burgers", "Chicken Tikka Loaded Pizza", "Juicy roasted chicken tikka with creamy garlic drizzle.", "🍗", "#DC2626", 18900, 22900, 14, False, True, 16),
            ("pizzas-burgers", "Crispy Aloo Tikki Burger", "Toasted bun, crunchy patty, mayo, lettuce & onion.", "🍔", "#EA580C", 6900, 8900, 25, True, False, 10),
            ("pizzas-burgers", "Double Cheese Chicken Burger", "Crispy chicken fillet stacked with double cheddar slice.", "🍔", "#B91C1C", 11900, 13900, 18, False, True, 12),
            # Maggi & Quick Bites
            ("maggi-bites", "Hostel Special Masala Maggi", "Extra spicy double-masala Maggi just like 2 AM cravings.", "🍜", "#EAB308", 4500, 5500, 40, True, True, 8),
            ("maggi-bites", "Loaded Cheese Butter Maggi", "Creamy butter Maggi topped with melted cheese & oregano.", "🧀", "#F59E0B", 6500, 8000, 35, True, True, 9),
            ("maggi-bites", "Double Egg Masala Maggi", "Fluffy scrambled eggs tossed in fiery masala noodles.", "🍳", "#CA8A04", 7000, 8500, 30, False, True, 10),
            ("maggi-bites", "Peri Peri Crinkle Fries", "Crispy golden fries dusted with bold peri-peri seasoning.", "🍟", "#EF4444", 7900, 9900, 28, True, False, 9),
            ("maggi-bites", "Cheesy Garlic Breadsticks", "4 oven-baked garlic sticks with herb dipping sauce.", "🥖", "#D97706", 8900, 10900, 16, True, False, 11),
            # Cool Drinks & Shakes
            ("drinks-shakes", "Thick Cold Coffee Shake", "Chilled cafe-style cold coffee blended with ice cream.", "🧋", "#78350F", 6900, 8500, 30, True, True, 5),
            ("drinks-shakes", "Oreo Crumble Thickshake", "Rich chocolate shake loaded with crushed Oreo biscuits.", "🥤", "#334155", 8900, 10900, 22, True, False, 6),
            ("drinks-shakes", "Chilled Coca-Cola (750ml)", "Ice-cold party bottle for roommates.", "🥤", "#DC2626", 4500, 4500, 50, True, False, 2),
            ("drinks-shakes", "Chilled Sprite (750ml)", "Refreshing lemon-lime soda straight from the chiller.", "🍋", "#16A34A", 4500, 4500, 48, True, False, 2),
            ("drinks-shakes", "Red Bull Energy Drink (250ml)", "Exam night survival fuel, served chilled.", "⚡", "#1D4ED8", 12500, 12500, 24, True, True, 2),
            # Late-Night Combos
            ("combos", "Study Night Saver Combo", "1 DMart Butter Popcorn + 1 Cheese Maggi + 1 Cold Drink.", "📚", "#7C3AED", 13900, 17500, 20, True, True, 10),
            ("combos", "Movie & Popcorn Room Box", "2 Cheese Popcorns + 2 Samosas + Nachos + 750ml Coke.", "🎬", "#DB2777", 21900, 27900, 15, True, True, 12),
            ("combos", "Roommates Pizza Feast (4 ppl)", "2 Medium Pizzas + Peri Peri Fries + 2 Cold Drinks.", "🎉", "#FF5200", 36900, 46900, 4, True, True, 18),
        ]
        for slug, name, desc, emoji, color, price, mrp, stock, is_veg, best, prep in products:
            db.add(
                Product(
                    category_id=cat_map[slug],
                    name=name,
                    description=desc,
                    emoji=emoji,
                    accent_color=color,
                    price_paise=price,
                    mrp_paise=mrp,
                    stock_qty=stock,
                    is_veg=is_veg,
                    is_bestseller=best,
                    prep_minutes=prep,
                    is_available=True,
                )
            )
        db.commit()

    if db.query(Order).count() == 0:
        student1 = db.query(User).filter_by(phone="7777777777").first()
        student2 = db.query(User).filter_by(phone="7777777776").first()
        rider1 = db.query(User).filter_by(phone="8888888888").first()
        admin = db.query(User).filter_by(phone="9999999999").first()
        all_products = {p.name: p for p in db.query(Product).all()}
        now = datetime.now(timezone.utc)

        samples = [
            {
                "code": "HB-1001",
                "user": student1,
                "rider": rider1,
                "status": "delivered",
                "payment_mode": "online",
                "payment_status": "paid",
                "cod_collected": False,
                "otp": "4821",
                "mins_ago": 140,
                "items": [("DMart Cheese Burst Popcorn", 2), ("Tandoori Paneer Tikka Pizza", 1)],
                "note": "Call when reaching 3rd floor stairs",
            },
            {
                "code": "HB-1002",
                "user": student2,
                "rider": rider1,
                "status": "out_for_delivery",
                "payment_mode": "cod",
                "payment_status": "pending",
                "cod_collected": False,
                "otp": "7394",
                "mins_ago": 24,
                "items": [("Loaded Cheese Butter Maggi", 2), ("Thick Cold Coffee Shake", 1)],
                "note": "Keep extra oregano packets",
            },
            {
                "code": "HB-1003",
                "user": student1,
                "rider": None,
                "status": "preparing",
                "payment_mode": "online",
                "payment_status": "paid",
                "cod_collected": False,
                "otp": "5160",
                "mins_ago": 12,
                "items": [("Crispy Aloo Samosa (2 pcs)", 2), ("Mirchi Bajji Plate (4 pcs)", 1), ("Chilled Sprite (750ml)", 1)],
                "note": "Extra mint chutney please",
            },
            {
                "code": "HB-1004",
                "user": student2,
                "rider": None,
                "status": "new",
                "payment_mode": "online",
                "payment_status": "paid",
                "cod_collected": False,
                "otp": "8245",
                "mins_ago": 3,
                "items": [("Study Night Saver Combo", 1), ("DMart Classic Butter Popcorn", 1)],
                "note": "Exam preparation order — urgent!",
            },
        ]

        for s in samples:
            subtotal = 0
            order_items = []
            for pname, qty in s["items"]:
                prod = all_products[pname]
                line_total = prod.price_paise * qty
                subtotal += line_total
                order_items.append(
                    OrderItem(
                        product_id=prod.id,
                        product_name_snapshot=prod.name,
                        product_emoji_snapshot=prod.emoji,
                        unit_price_paise=prod.price_paise,
                        quantity=qty,
                        line_total_paise=line_total,
                    )
                )
            fee = 0 if subtotal >= 14900 else 1500
            total = subtotal + fee
            ts = now - timedelta(minutes=s["mins_ago"])
            order = Order(
                order_code=s["code"],
                customer_id=s["user"].id,
                delivery_partner_id=s["rider"].id if s["rider"] else None,
                customer_name=s["user"].name,
                customer_phone=s["user"].phone,
                hostel_block=s["user"].hostel_block or "Block A",
                room_number=s["user"].room_number or "101",
                customer_note=s["note"],
                subtotal_paise=subtotal,
                delivery_fee_paise=fee,
                discount_paise=0,
                total_paise=total,
                payment_mode=s["payment_mode"],
                payment_status=s["payment_status"],
                status=s["status"],
                delivery_otp=s["otp"],
                cod_collected=s["cod_collected"],
                created_at=ts,
                updated_at=ts,
                items=order_items,
            )
            db.add(order)
            db.flush()

            gw_oid = f"order_{s['code'].lower()}"
            gw_pid = f"pay_{s['code'].lower()}" if s["payment_status"] == "paid" else None
            sig = generate_razorpay_signature(gw_oid, gw_pid) if gw_pid else None
            db.add(
                Payment(
                    order_id=order.id,
                    gateway="razorpay" if s["payment_mode"] == "online" else "cod",
                    gateway_order_id=gw_oid,
                    gateway_payment_id=gw_pid,
                    signature=sig,
                    method="upi" if s["payment_mode"] == "online" else "cod",
                    amount_paise=total,
                    status="captured" if s["payment_status"] == "paid" else "created",
                    verified_at=ts if s["payment_status"] == "paid" else None,
                    created_at=ts,
                )
            )
            db.add(
                OrderStatusLog(
                    order_id=order.id,
                    old_status=None,
                    new_status="new",
                    changed_by_id=s["user"].id,
                    changed_by_name=s["user"].name,
                    note="Order placed",
                    created_at=ts,
                )
            )
            if s["status"] in ("preparing", "out_for_delivery", "delivered"):
                db.add(
                    OrderStatusLog(
                        order_id=order.id,
                        old_status="new",
                        new_status="preparing",
                        changed_by_id=admin.id,
                        changed_by_name=admin.name,
                        note="Accepted and started preparing",
                        created_at=ts + timedelta(minutes=2),
                    )
                )
            if s["status"] in ("out_for_delivery", "delivered"):
                db.add(
                    OrderStatusLog(
                        order_id=order.id,
                        old_status="preparing",
                        new_status="out_for_delivery",
                        changed_by_id=rider1.id,
                        changed_by_name=rider1.name,
                        note="Picked up for delivery",
                        created_at=ts + timedelta(minutes=10),
                    )
                )
            if s["status"] == "delivered":
                db.add(
                    OrderStatusLog(
                        order_id=order.id,
                        old_status="out_for_delivery",
                        new_status="delivered",
                        changed_by_id=rider1.id,
                        changed_by_name=rider1.name,
                        note="Delivered with 4-digit OTP verification",
                        created_at=ts + timedelta(minutes=18),
                    )
                )
        db.commit()
