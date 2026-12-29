"""Fictional Bengaluru visits. No phone numbers or real addresses."""

from .models import Customer, Technician, Visit

_ROWS = [
    ("Aditi Rao", "Jayanagar", "Washing machine", 9, None),
    ("Arjun Sharma", "BTM Layout", "Air conditioner", 9, "Hindi"),
    ("Divya Nair", "Banashankari", "Refrigerator", 9, "English"),
    ("Karan Mehta", "JP Nagar", "Microwave", 11, "Hindi"),
    ("Nisha Patel", "Koramangala", "Air conditioner", 11, "Hindi"),
    ("Rohan Kumar", "Indiranagar", "Refrigerator", 11, "English"),
    ("Meera Joshi", "HSR Layout", "Washing machine", 14, None),
    ("Sanjay Prasad", "Wilson Garden", "Water purifier", 14, "English"),
    ("Priya Iyer", "Basavanagudi", "Microwave", 16, "English"),
    ("Vikram Singh", "Richmond Town", "Air conditioner", 16, "Hindi"),
]

VISITS = {
    f"SR-{number}": Visit(
        id=f"SR-{number}", customer_id=f"C-{number}", customer=name, area=area,
        appliance=appliance, hour=hour, language=language,
    )
    for number, (name, area, appliance, hour, language) in enumerate(_ROWS, start=1001)
}
CUSTOMERS = [
    Customer(id=v.customer_id, name=v.customer, area=v.area, language=v.language)
    for v in VISITS.values()
]
TECHNICIANS = [
    Technician(id=f"T-{i}", name=name)
    for i, name in enumerate(["Anil Kumar", "Sana Khan", "Rajesh Rao"], start=1)
]

WAITING = [
    ("Neha Jain", "Malleshwaram", "Microwave"),
    ("Manoj Das", "Hebbal", "Air conditioner"),
    ("Sara Ali", "Domlur", "Refrigerator"),
    ("Kavya Bhat", "Whitefield", "Washing machine"),
]
WAITING_CUSTOMERS = [
    Customer(id=f"W-{position}", name=name, area=area)
    for position, (name, area, _) in enumerate(WAITING, 1)
]
