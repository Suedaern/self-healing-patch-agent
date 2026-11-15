def cart_total(cart):
    total = 0
    for price, quantity in cart:
        total += price * quantity
    return total
