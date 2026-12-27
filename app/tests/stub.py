"""Fixed answers for automated tests only. The app itself has no such reader."""


class Fake:
    first_model = second_model = "fake"

    def first(self, page, strips=()):
        def f(section, label, value, part, date=None, sure=True):
            return dict(section=section, label=label, value=value, part=part, date=date, sure=sure, where=label)
        return {"patient": {"initials": "RK", "age": "52", "sex": "M"}, "facts": [
            f("stay", "Age", "52", 1), f("stay", "Sex", "M", 1), f("stay", "Admitted", "03/11/26", 1),
            f("allergy", "Allergy", "NKDA", 1), f("complaints", "Fever", "fever x 5 days", 1),
            f("complaints", "Chest pain", "No chest pain", 1), f("past", "Smoking", "Non smoker", 1),
            f("investigations", "TLC", "16,200", 2), f("diagnosis", "Impression", "R lower lobe pneumonia", 2),
            f("treatment", "Ceftriaxone", "Inj Ceftriaxone 7 g IV BD x 5 days", 3),
            f("course", "Day 3", "Fever settled. SpO2 96% RA", 3, "05/11/26"),
            f("condition", "Condition", "Stable, afebrile", 3), f("dcmeds", "Cefixime", "Tab Cefixime 200 mg BD x 5 days", 3),
            f("advice", "Diet", "Diabetic diet", 3), f("followup", "Review", "Review OPD after 1 week", 3)]}, ("fake", 0, 0)

    def second(self, strips, items):
        known = {f["label"]: f["value"].replace("7 g", "1 g") for f in self.first(b"")[0]["facts"]}
        return {"items": [{"id": i["id"], "value": known.get(i["label"])} for i in items], "missed": []}, ("fake", 0, 0)

    def third(self, strips, items):
        return self.second(strips, items)[0], ("fake", 0, 0)

    def course(self, facts):
        return "Fever settled by 05/11/26, with SpO2 96% on room air.", ("fake", 0, 0)
