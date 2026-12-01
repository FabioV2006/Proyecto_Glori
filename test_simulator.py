import unittest
from decimal import Decimal, localcontext

from glori.simulator import schedule, simulate


def loan(*modes):
    return dict(principal="1000", tea="25", late_tea="60",
                periods=[dict(grace=mode, days=0) for mode in modes])


class SimulatorTests(unittest.TestCase):
    def test_odd_quincenas_and_maximum(self):
        for count in range(1, 7):
            with self.subTest(count=count):
                result = simulate(loan(*(["normal"] * count)))
                self.assertEqual(result["period_count"], count)
                self.assertEqual([row["day"] for row in result["rows"]], list(range(15, 15 * (count + 1), 15)))
                self.assertEqual(result["rows"][-1]["closing"], Decimal("0.00"))
        with self.assertRaisesRegex(ValueError, "1 a 6 cuotas"):
            simulate(loan(*(["normal"] * 7)))
        self.assertEqual(simulate({**loan("normal", "normal"), "months": 1})["period_count"], 2)

    def test_class_example_with_total_grace_and_rate_change(self):
        periods = loan("total", *["normal"] * 7)["periods"]
        with localcontext() as context:
            context.prec = 80
            result = schedule(Decimal("1440000"), [Decimal(9)] * 4 + [Decimal(8)] * 4,
                              Decimal("0"), periods, period_days=180)
        rows = result["rows"]
        self.assertEqual([row["rate_percent"] for row in rows], ["4.4030651"] * 4 + ["3.9230485"] * 4)
        # La captura usa precisión abierta. Con el factor de anualidad a siete
        # decimales, el tramo de 8 % cambia un céntimo y la última cuota liquida el saldo.
        self.assertEqual([str(row["payment"]) for row in rows],
                         ["0.00"] + ["254225.60"] * 3 + ["251372.55"] * 3 + ["251372.51"])
        self.assertEqual([str(row["closing"]) for row in rows], [
            "1503404.14", "1315374.40", "1119065.59", "914113.18",
            "698601.73", "474635.67", "241883.31", "0.00",
        ])

    def test_full_price_and_optional_repricing(self):
        case = {**loan("total", "normal", "normal", "normal"),
                "principal": "400", "rate_change": {"period": 3, "tea": "20"}}
        result = simulate(case)
        self.assertEqual(result["principal"], Decimal("400.00"))
        self.assertEqual([row["tea"] for row in result["rows"]], ["25.0000000"] * 2 + ["20.0000000"] * 2)
        self.assertEqual(result["rows"][-1]["closing"], 0)
        with self.assertRaises(ValueError):
            simulate({**case, "initial": "0"})
        with self.assertRaisesRegex(ValueError, "segunda"):
            simulate({**case, "rate_change": {"period": 1, "tea": "20"}})

    def test_grace_and_five_days_late(self):
        case = loan("total", "normal", "normal", "normal")
        case["periods"][2]["days"] = 5
        result = simulate(case)
        self.assertEqual(result["rows"][0]["rate_percent"], "0.9341005")
        expected = [
            ("1000.00", "9.34", "0.00", "0.00", "1009.34", "0.00", "0.00"),
            ("1009.34", "9.43", "342.75", "333.32", "676.02", "0.00", "342.75"),
            ("676.02", "6.31", "342.75", "336.44", "339.58", "2.24", "344.99"),
            ("339.58", "3.17", "342.75", "339.58", "0.00", "0.00", "342.75"),
        ]
        for i, (row, values) in enumerate(zip(result["rows"], expected, strict=True)):
            self.assertEqual(row["day"], (i+1)*15)
            self.assertEqual(row["late_percent"], "0.6549181" if i == 2 else "0.0000000")
            for name, value in zip(("opening","interest","payment","capital","closing","penalty","total"), values):
                self.assertEqual(row[name], Decimal(value), (i, name))
        self.assertEqual(result["total"], Decimal("1030.49"))

    def test_rate_input_precision(self):
        for field in ("tea", "late_tea"):
            case = loan("normal", "normal")
            simulate({**case, field: "25.1234567"})
            with self.assertRaisesRegex(ValueError, "7 decimales"):
                simulate({**case, field: "25.12345678"})

    def test_store_loan_limit(self):
        case = loan("normal", "normal")
        self.assertEqual(simulate({**case, "principal": "2000.00"})["principal"], Decimal("2000.00"))
        with self.assertRaisesRegex(ValueError, "tope"):
            simulate({**case, "principal": "2000.01"})

    def test_interleaved_grace_and_seven_decimals(self):
        result = simulate(loan("normal", "total", "normal", "normal"))
        first, total, _, last = result["rows"]
        self.assertEqual(first["payment"], last["payment"])
        self.assertEqual(total["payment"], 0)
        self.assertEqual(total["opening"] + total["interest"], total["closing"])
        self.assertEqual(last["closing"], 0)
        self.assertEqual(result["total"], result["principal"] + result["interest"])

    def test_input_rules(self):
        for name, values in dict(principal=[0,-1000000,"NaN"], tea=[0,-25], late_tea=[0,-60],
                                 months=[0,-2,1.5,True,4], periods=[[],[{},{}]]).items():
            for value in values:
                with self.subTest(name=name, value=value), self.assertRaises(ValueError):
                    simulate({**loan("normal","normal"), name:value})
        for days in [-1, 1.5, True]:
            case = loan("normal", "normal")
            case["periods"][0]["days"] = days
            with self.assertRaises(ValueError):
                simulate(case)
        for case in [loan("total","partial"), loan("bad","normal"),
                     {**loan("normal","normal"), "capitalization_days":30}]:
            with self.assertRaises(ValueError):
                simulate(case)
        with self.assertRaisesRegex(ValueError, "última cuota"):
            simulate(loan("normal", "total"))
        with self.assertRaisesRegex(ValueError, "no admite días de demora"):
            case = loan("total", "normal")
            case["periods"][0]["days"] = 5
            simulate(case)
