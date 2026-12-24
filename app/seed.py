from sqlalchemy.orm import Session

from app.config import settings
from app.models import (
    Category,
    Product,
    StoreSettings,
    User,
)
from app.security import hash_password


def seed_database(db: Session) -> None:
    st = db.get(StoreSettings, 1)
    if not st:
        st = StoreSettings(
            id=1,
            upi_id=settings.default_upi_id or None,
            upi_payee_name=settings.default_upi_payee_name or "HostelBite",
        )
        db.add(st)
        db.commit()
    elif not (st.upi_id and st.upi_id.strip()) and settings.default_upi_id:
        st.upi_id = settings.default_upi_id
        if not st.upi_payee_name:
            st.upi_payee_name = settings.default_upi_payee_name or "HostelBite"
        db.commit()

    if db.query(User).filter(User.role == "admin").count() == 0:
        admin = User(
            name=settings.admin_name,
            phone=settings.admin_phone,
            email=settings.admin_email,
            password_hash=hash_password(settings.admin_password),
            role="admin",
            hostel_block="Main Counter",
            room_number="Shop 1",
        )
        db.add(admin)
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
    # Keep orders, customers, and delivery team 100% fresh for real business launch.
