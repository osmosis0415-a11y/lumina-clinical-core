"""Steps shared by the two browser runs."""


def check_all(g, picture=None):
    """Confirms everything as a careful person would, and counts the taps."""
    taps = 0
    for _ in range(200):
        g.wait_for_timeout(90)
        if g.locator(".paper").count():
            return taps
        if picture and g.locator("[data-a=alt]").count():
            g.wait_for_timeout(400)
            g.screenshot(path=picture)
            picture = None
        for button in ("[data-a=alt]", ".r.ask:not(:has(.pair)) [data-a=ok]", "[data-a=match]", ".go [data-k=summary]"):
            if g.locator(button).count():
                g.locator(button).first.click()
                taps += 1
                break
    raise AssertionError("checking did not finish")
