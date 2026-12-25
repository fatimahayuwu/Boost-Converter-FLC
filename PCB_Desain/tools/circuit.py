"""
Isi rangkaian: Boost Vin 5-12 V -> Vout 12 V, Iout 0.6 A, fsw 150 kHz,
kontrol PI anti-windup + fuzzy di ESP32 DevKit V1 30 pin.

Komponen dalam satu blok disambung dengan KABEL. Label net hanya untuk sambungan
antar blok. Koordinat dalam satuan grid (1 grid = 2.54 mm).

Acuan: "Desain Boost Converter 12 V Kontrol Digital ESP32 (PI Anti-Windup dan Fuzzy).md"
+ revisi (P-MOSFET, OVP LM339, clamp VDD_DRV, pembagi 56k/10k, INA226 x2,
catu ESP lewat pin VIN DevKit dengan dioda D6).
"""
from gen_schematic import Sch, pick_fp, PROJ, NC, FP_DIP8, FP_ESP, FP_INA, FP_MP

TITLE = "Boost Converter 12 V - PI + Fuzzy ESP32"
COMMENT = "Vin 5-12 V -> 12 V / 0.6 A, fsw 150 kHz"


def build():
    s = Sch()
    W, P, LP, LA = s.wire, s.P, s.label_pin, s.label_at

    FP_R = "Resistor_SMD:R_1206_3216Metric"
    FP_C = "Capacitor_SMD:C_1206_3216Metric"
    FP_RS = "Resistor_SMD:R_2512_6332Metric"
    FP_CE_MOD = pick_fp("Capacitor_SMD:CP_Elec_8x10.5", "Capacitor_SMD:CP_Elec_8x10")
    FP_CE8 = pick_fp("Capacitor_THT:CP_Radial_D8.0mm_P3.50mm")
    FP_L = pick_fp("Inductor_SMD:L_12x12mm_H8mm")
    FP_SMA = pick_fp("Diode_SMD:D_SMA")
    FP_DO41 = pick_fp("Diode_THT:D_DO-41_SOD81_P10.16mm_Horizontal")
    FP_SOD123 = pick_fp("Diode_SMD:D_SOD-123")
    FP_SOT23 = pick_fp("Package_TO_SOT_SMD:SOT-23")
    FP_TO220 = pick_fp("Package_TO_SOT_THT:TO-220-3_Vertical")
    FP_DIP14 = pick_fp("Package_DIP:DIP-14_W7.62mm")
    FP_LED = pick_fp("LED_THT:LED_D3.0mm")
    FP_FUSE = pick_fp("Fuse:Fuseholder_Cylinder-5x20mm_Schurter_0031_8201_Horizontal_Open")
    FP_NT = pick_fp("NetTie:NetTie-2_SMD_Pad0.5mm")
    FP_TB = pick_fp("TerminalBlock_Phoenix:TerminalBlock_Phoenix_MKDS-1,5-2-5.08_1x02_P5.08mm_Horizontal")
    FP_TP = pick_fp("TestPoint:TestPoint_Loop_D2.50mm_Drill1.0mm")
    for fp in (FP_R, FP_C, FP_RS, FP_DIP8, FP_INA, FP_MP):
        pick_fp(fp)

    R, C, CP = "Device:R", "Device:C", "Device:C_Polarized"
    SCH, ZEN = "Device:D_Schottky", "Device:D_Zener"
    TB = "Connector:Screw_Terminal_01x02"
    INA = f"{PROJ}:INA226_Module"
    CMP = "Comparator:LM339"

    # =========================================================
    # 1. INPUT, PROTEKSI POLARITAS, SENSOR ARUS INPUT
    # =========================================================
    s.box(4, 4, 62, 50, "1. INPUT, PROTEKSI POLARITAS, SENSOR ARUS INPUT")
    s.place("J1", TB, "IN 5-12V", FP_TB, 8, 15, {"1": "PGND", "2": "VIN_RAW"}, rot=180)
    s.place("F1", "Device:Fuse", "T3.15A", FP_FUSE, 16, 14, {"1": "VIN_RAW", "2": "VIN_F"}, rot=90)
    s.place("Q2", "Transistor_FET:AO3401A", "AO3401A", FP_SOT23, 26, 15,
            {"G": "QG", "D": "VIN_F", "S": "VIN_P"}, rot=90)
    s.place("D1", ZEN, "BZT52C10", FP_SOD123, 31, 19.5, {"1": "VIN_P", "2": "QG"}, rot=270)
    s.place("R1", R, "10k", FP_R, 34, 24, {"1": "QG", "2": "PGND"})
    s.place("U6", INA, "INA226 IN (0x40)", FP_INA, 44, 16,
            {"VCC": "3V3", "GND": "AGND", "SCL": "SCL", "SDA": "SDA", "ALE": NC,
             "VBS": "VIN", "IN-": "VIN", "IN+": "VIN_P"})
    W(P("J1", "2"), P("F1", "1"))
    W(P("F1", "2"), P("Q2", "D"))
    W(P("Q2", "S"), P("U6", "IN+"))
    W(P("D1", "1"), (31, 14))
    W(P("Q2", "G"), (26, 21), P("D1", "2"))
    W(P("D1", "2"), (34, 21), P("R1", "1"))
    W((37, 14), (37, 11)); LA("VIN_P", 37, 11, "U")
    W(P("U6", "IN-"), (56, 14)); LA("VIN", 56, 14, "R")
    W(P("U6", "VBS"), (49, 15), (49, 14))
    W(P("J1", "1"), (12, 15), (12, 30))
    W(P("R1", "2"), (34, 30))
    W((12, 30), (40, 30)); LA("PGND", 40, 30, "R")
    for k in ("VCC", "GND", "SCL", "SDA"):
        LP("U6", k)
    s.text("Q2: P-MOSFET proteksi polaritas (rugi ~0.16 W).\n"
           "D1: clamp Vgs Q2 <= 10 V (Vgs maks AO3401A 12 V).\n"
           "U6: alamat 0x40 (A0=A1=GND). Shunt modul R100 DIGANTI R020.", 6, 38)

    # =========================================================
    # 2. POWER STAGE BOOST
    # =========================================================
    s.box(64, 4, 146, 50, "2. POWER STAGE BOOST")
    s.place("C1", CP, "220uF 35V", FP_CE_MOD, 69, 20, {"1": "VIN", "2": "PGND"})
    s.place("C2", C, "10uF 25V", FP_C, 76, 20, {"1": "VIN", "2": "PGND"})
    s.place("L1", "Device:L", "47uH", FP_L, 84, 14, {"1": "VIN", "2": "VSW"}, rot=90)
    s.place("Q1", "Transistor_FET:IRLZ44N", "IRLZ44N", FP_TO220, 93, 20,
            {"G": "GATE", "D": "VSW", "S": "SRC"})
    s.place("D2", SCH, "SS34", FP_SMA, 100, 14, {"1": "VOUT", "2": "VSW"}, rot=180)
    s.place("R2", R, "15", FP_R, 86, 20, {"1": "GATE_DRV", "2": "GATE"}, rot=90)
    s.place("R3", R, "10k", FP_R, 91, 24.5, {"1": "GATE", "2": "SRC"})
    s.place("RS1", R, "50m", FP_RS, 94, 28, {"1": "SRC", "2": "PGND"})
    LA("VIN", 66, 14, "L")
    W((66, 14), P("L1", "1"))
    for ref, x in (("C1", 69), ("C2", 76)):
        W(P(ref, "1"), (x, 14))
        W(P(ref, "2"), (x, 34))
    W(P("L1", "2"), (94, 14), P("D2", "2"))
    W((94, 14), P("Q1", "D"))
    W((90, 14), (90, 11)); LA("VSW", 90, 11, "U")
    W(P("R2", "2"), P("Q1", "G"))
    W((88, 20), (88, 23)); LA("GATE", 88, 23, "D")
    W(P("R2", "1"), (84.5, 23)); LA("GATE_DRV", 84.5, 23, "D")
    W(P("R3", "1"), P("Q1", "G"))
    W(P("Q1", "S"), P("RS1", "1"))
    W(P("R3", "2"), (94, 26))
    W((94, 24), (97, 24)); LA("SRC", 97, 24, "R")
    W(P("RS1", "2"), (94, 34))
    W(P("D2", "1"), (140, 14)); LA("VOUT", 140, 14, "R")
    for ref, lib, val, fp, x in (("C3", CP, "220uF 35V LESR", FP_CE8, 104),
                                 ("C4", C, "10uF 25V", FP_C, 114),
                                 ("C5", C, "10uF 25V", FP_C, 120),
                                 ("C6", C, "10uF 25V", FP_C, 126)):
        s.place(ref, lib, val, fp, x, 20, {"1": "VOUT", "2": "PGND"})
        W(P(ref, "1"), (x, 14))
        W(P(ref, "2"), (x, 34))
    s.place("R4", R, "1k", FP_R, 132, 18.5, {"1": "VOUT", "2": "LED_A"})
    s.place("LED1", "Device:LED", "LED", FP_LED, 132, 24, {"1": "PGND", "2": "LED_A"}, rot=90)
    W(P("R4", "1"), (132, 14))
    W(P("R4", "2"), P("LED1", "2"))
    W(P("LED1", "1"), (132, 34))
    s.place("NT1", "Device:NetTie_2", "NetTie", FP_NT, 139, 34, {"1": "PGND", "2": "AGND"})
    LA("PGND", 66, 34, "L")
    W((66, 34), P("NT1", "1"))
    W(P("NT1", "2"), (142, 34)); LA("AGND", 142, 34, "R")
    s.text("R4+LED1 = bleeder ~10 mA + indikator.\n"
           "NT1 = star point PGND-AGND (dekat C3-).", 100, 40)

    # =========================================================
    # 3. OUTPUT, SENSOR ARUS OUTPUT, TEST POINT
    # =========================================================
    s.box(148, 4, 229, 50, "3. OUTPUT, SENSOR ARUS OUTPUT, TEST POINT")
    s.place("U7", INA, "INA226 OUT (0x41)", FP_INA, 160, 16,
            {"VCC": "3V3", "GND": "AGND", "SCL": "SCL", "SDA": "SDA", "ALE": NC,
             "VBS": "VOUT_LOAD", "IN-": "VOUT_LOAD", "IN+": "VOUT"})
    s.place("J2", TB, "OUT 12V", FP_TB, 184, 14, {"1": "VOUT_LOAD", "2": "PGND"})
    LA("VOUT", 150, 14, "L")
    W((150, 14), P("U7", "IN+"))
    for k in ("VCC", "GND", "SCL", "SDA"):
        LP("U7", k)
    W(P("U7", "IN-"), P("J2", "1"))
    W(P("U7", "VBS"), (165, 15), (165, 14))
    W(P("J2", "2"), (180, 15), (180, 20)); LA("PGND", 180, 20, "D")
    for i, (ref, net) in enumerate([("TP1", "VIN"), ("TP2", "VSW"), ("TP3", "VOUT"),
                                    ("TP4", "PGND"), ("TP5", "AGND"), ("TP6", "GATE")]):
        s.place(ref, "Connector:TestPoint", net, FP_TP, 156 + i * 12, 38, {"1": net})
        LP(ref, "1")
    s.text("U7: alamat 0x41 (A0=VS, A1=GND). Shunt bawaan R100 tetap (maks 0.82 A).", 150, 27)

    # =========================================================
    # 4. GATE DRIVER DAN CATU DRIVER
    # =========================================================
    s.box(4, 54, 100, 108, "4. GATE DRIVER DAN CATU DRIVER")
    s.place("R6", R, "1k", FP_R, 14, 68, {"1": "PWM", "2": "G_IN"}, rot=90)
    s.place("R7", R, "10k", FP_R, 26, 72, {"1": "G_IN", "2": "PGND"})
    s.place("U2", f"{PROJ}:TC4427A", "TC4427A", FP_DIP8, 40, 70,
            {"INA": "G_IN", "INB": "G_IN", "NC": NC, "OUTA": "GATE_DRV", "OUTB": "GATE_DRV",
             "VDD": "VDD_DRV", "GND": "PGND"})
    s.place("D3", SCH, "1N5819", FP_DO41, 34, 62, {"1": "VDD_DRV", "2": "VIN_P"}, rot=180)
    s.place("D4", SCH, "1N5819", FP_DO41, 56, 58, {"1": "VD6", "2": "VOUT"}, rot=180)
    s.place("R5", R, "100", FP_R, 62, 58, {"1": "VD6", "2": "VDD_DRV"}, rot=90)
    s.place("D5", ZEN, "1N4743A", FP_DO41, 72, 65.5, {"1": "VDD_DRV", "2": "PGND"}, rot=270)
    s.place("C7", C, "10uF 25V", FP_C, 82, 66, {"1": "VDD_DRV", "2": "PGND"})
    s.place("C8", C, "100nF", FP_C, 90, 66, {"1": "VDD_DRV", "2": "PGND"})
    LA("PWM", 8, 68, "L")
    W((8, 68), P("R6", "1"))
    W(P("R6", "2"), (32, 68), (32, 70), P("U2", "INB"))
    W((32, 69), P("U2", "INA"))
    W((20, 68), (20, 65)); LA("G_IN", 20, 65, "U")
    W(P("R7", "1"), (26, 68))
    W(P("R7", "2"), (26, 78))
    W(P("U2", "OUTA"), (48, 69))
    W(P("U2", "OUTB"), (48, 70), (48, 69))
    W((48, 69), (52, 69)); LA("GATE_DRV", 52, 69, "R")
    LA("VIN_P", 28, 62, "L")
    W((28, 62), P("D3", "2"))
    W(P("D3", "1"), (93, 62)); LA("VDD_DRV", 93, 62, "R")
    W(P("U2", "VDD"), (40, 62))
    LA("VOUT", 50, 58, "L")
    W((50, 58), P("D4", "2"))
    W(P("D4", "1"), P("R5", "1"))
    W(P("R5", "2"), (66, 58), (66, 62))
    W(P("D5", "1"), (72, 62))
    W(P("D5", "2"), (72, 78))
    for ref, x in (("C7", 82), ("C8", 90)):
        W(P(ref, "1"), (x, 62))
        W(P(ref, "2"), (x, 78))
    W(P("U2", "GND"), (40, 78))
    LA("PGND", 22, 78, "L")
    W((22, 78), (90, 78))
    s.text("VDD_DRV = maks(VIN_P, VOUT) - 0.3 V: start dari Vin, lalu ~11 V dari Vout.\n"
           "D5 + R5: clamp 13 V (Vgs maks IRLZ44N 16 V, VDD maks TC4427A 18 V).\n"
           "R7: G_IN LOW saat ESP32 boot / reset.", 6, 90)

    # =========================================================
    # 5. PROTEKSI HARDWARE (LM339)
    # =========================================================
    s.box(102, 54, 204, 108, "5. PROTEKSI HARDWARE: ARUS PUNCAK (A,B) + TEGANGAN LEBIH (C,D)")
    # --- OCP ---
    s.place("U4", CMP, "LM339", FP_DIP14, 132, 69, {"2": "G_IN", "4": "SENSE", "5": "VREF_OCP"}, unit=1)
    s.place("U4", CMP, "LM339", FP_DIP14, 132, 81, {"1": "TRIP_N", "6": "SENSE", "7": "VREF_OCP"}, unit=2)
    s.place("R8", R, "1k", FP_R, 114, 76, {"1": "SRC", "2": "SENSE"}, rot=90)
    s.place("C10", C, "470pF", FP_C, 119, 80, {"1": "SENSE", "2": "PGND"})
    s.place("R9", R, "22k", FP_R, 126, 63.5, {"1": "3V3", "2": "VREF_OCP"})
    s.place("R10", R, "1k", FP_R, 122.5, 66, {"1": "PGND", "2": "VREF_OCP"}, rot=90)
    s.place("R14", R, "10k", FP_R, 139, 76.5, {"1": "3V3", "2": "TRIP_N"})
    W((123, 70), P("U4", "4"))
    W((123, 82), P("U4", "6"))
    W((123, 70), (123, 82))
    LA("SRC", 108, 76, "L")
    W((108, 76), P("R8", "1"))
    W(P("R8", "2"), (123, 76))
    W(P("C10", "1"), (119, 76))
    W(P("C10", "2"), (119, 84)); LA("PGND", 119, 84, "D")
    W((126, 68), P("U4", "5"))
    W((126, 80), P("U4", "7"))
    W((126, 68), (126, 80))
    W(P("R9", "1"), (126, 61)); LA("3V3", 126, 61, "U")
    W(P("R9", "2"), (126, 68))
    W((126, 66), P("R10", "2"))
    W(P("R10", "1"), (119, 66)); LA("PGND", 119, 66, "L")
    W(P("U4", "2"), (138, 69)); LA("G_IN", 138, 69, "R")
    W(P("U4", "1"), (143, 81)); LA("TRIP_N", 143, 81, "R")
    W(P("R14", "1"), (139, 74)); LA("3V3", 139, 74, "U")
    W(P("R14", "2"), (139, 81))
    # --- OVP ---
    s.place("U4", CMP, "LM339", FP_DIP14, 176, 69, {"13": "G_IN", "10": "VOUT_S", "11": "VREF_OVP"}, unit=3)
    s.place("U4", CMP, "LM339", FP_DIP14, 176, 81, {"14": "OVP_N", "8": "VOUT_S", "9": "VREF_OVP"}, unit=4)
    s.place("R11", R, "10k", FP_R, 170, 63.5, {"1": "3V3", "2": "VREF_OVP"})
    s.place("R12", R, "22k", FP_R, 166.5, 66, {"1": "AGND", "2": "VREF_OVP"}, rot=90)
    s.place("R13", R, "1M", FP_R, 174.5, 86, {"1": "VREF_OVP", "2": "OVP_N"}, rot=90)
    s.place("R15", R, "10k", FP_R, 186, 76.5, {"1": "3V3", "2": "OVP_N"})
    W((167, 70), P("U4", "10"))
    W((167, 82), P("U4", "8"))
    W((167, 70), (167, 82))
    LA("VOUT_S", 160, 76, "L")
    W((160, 76), (167, 76))
    W((170, 68), P("U4", "11"))
    W((170, 80), P("U4", "9"))
    W((170, 68), (170, 86))
    W(P("R11", "1"), (170, 61)); LA("3V3", 170, 61, "U")
    W(P("R11", "2"), (170, 68))
    W((170, 66), P("R12", "2"))
    W(P("R12", "1"), (163, 66)); LA("AGND", 163, 66, "L")
    W((170, 86), P("R13", "1"))
    W(P("R13", "2"), (183, 86), (183, 81))
    W(P("U4", "13"), (182, 69)); LA("G_IN", 182, 69, "R")
    W(P("U4", "14"), (190, 81)); LA("OVP_N", 190, 81, "R")
    W(P("R15", "1"), (186, 74)); LA("3V3", 186, 74, "U")
    W(P("R15", "2"), (186, 81))
    # --- catu LM339 ---
    s.place("U4", CMP, "LM339", FP_DIP14, 140, 97, {"3": "VDD_DRV", "12": "PGND"}, unit=5)
    s.place("C9", C, "100nF", FP_C, 146, 97, {"1": "VDD_DRV", "2": "PGND"})
    LA("VDD_DRV", 134, 92, "L")
    W((134, 92), (146, 92))
    W(P("U4", "3"), (139, 92))
    W(P("C9", "1"), (146, 92))
    LA("PGND", 134, 102, "L")
    W((134, 102), (146, 102))
    W(P("U4", "12"), (139, 102))
    W(P("C9", "2"), (146, 102))
    s.text("OCP: VREF 3.3x1/23 = 0.1435 V / 0.05 ohm = 2.87 A puncak (cycle-by-cycle)\n"
           "OVP: VREF 3.3x22/32 = 2.27 V x 6.6 = 15.0 V, histeresis ~0.15 V (R13)\n"
           "A,C menarik G_IN ke LOW langsung. B,D = flag ke ESP32 (fault MCPWM).", 152, 94)

    # =========================================================
    # 6. SENSOR ADC
    # =========================================================
    s.box(206, 54, 229, 108, "6. SENSOR ADC")
    for (rt, rb, cc, top, mid, vt, vb), y0 in (
            (("R16", "R17", "C11", "VOUT", "VOUT_S", "56k", "10k"), 62),
            (("R18", "R19", "C12", "VIN", "VIN_S", "47k", "10k"), 84)):
        s.place(rt, R, vt, FP_R, 210, y0 + 4, {"1": top, "2": mid})
        s.place(rb, R, vb, FP_R, 210, y0 + 11.5, {"1": mid, "2": "AGND"})
        s.place(cc, C, "10nF", FP_C, 215, y0 + 11.5, {"1": mid, "2": "AGND"})
        W(P(rt, "1"), (210, y0)); LA(top, 210, y0, "U")
        W(P(rt, "2"), P(rb, "1"))
        W((210, y0 + 8), (219, y0 + 8)); LA(mid, 219, y0 + 8, "R")
        W(P(cc, "1"), (215, y0 + 8))
        W(P(rb, "2"), (210, y0 + 16))
        W(P(cc, "2"), (215, y0 + 16))
        W((210, y0 + 16), (219, y0 + 16)); LA("AGND", 219, y0 + 16, "R")

    # =========================================================
    # 7. CATU ESP32
    # =========================================================
    s.box(4, 112, 100, 146, "7. CATU ESP32 (5 V KE PIN VIN DEVKIT)")
    s.place("U3", f"{PROJ}:MP1584_Module", "MP1584 5V", FP_MP, 20, 123,
            {"IN+": "VIN_P", "IN-": "PGND", "OUT+": "5V_BUCK", "OUT-": "PGND"})
    s.place("D6", SCH, "1N5819", FP_DO41, 32, 123, {"1": "5V_ESP", "2": "5V_BUCK"}, rot=180)
    s.place("C13", C, "10uF", FP_C, 50, 124, {"1": "3V3", "2": "AGND"})
    LA("VIN_P", 10, 123, "L")
    W((10, 123), P("U3", "IN+"))
    W(P("U3", "IN-"), (14, 124), (14, 130))
    W(P("U3", "OUT-"), (26, 124), (26, 130))
    LA("PGND", 10, 130, "L")
    W((10, 130), (26, 130))
    W(P("U3", "OUT+"), P("D6", "2"))
    W(P("D6", "1"), (38, 123)); LA("5V_ESP", 38, 123, "R")
    LP("C13", "1"); LP("C13", "2")
    for i, net in enumerate(["VIN_P", "VDD_DRV", "PGND", "AGND", "5V_ESP"]):
        ref = f"#FLG0{i + 1}"
        s.place(ref, "power:PWR_FLAG", "PWR_FLAG", "", 62 + i * 8, 121, {"1": net})
        LP(ref, "1")
    s.text("U3: setel ke 5.0 V SEBELUM ESP32 dipasang. 3V3 dibuat regulator DevKit.\n"
           "D6 + dioda USB di DevKit = OR otomatis: USB boleh dicolok kapan saja.\n"
           "Di Vin 5 V ESP hanya dapat ~3.1 V (masih jalan, mepet).", 6, 136)

    # =========================================================
    # 8. ESP32
    # =========================================================
    s.box(102, 112, 180, 146, "8. ESP32 DEVKIT V1 (30 PIN)")
    esp = {n: NC for n in ["EN", "VP", "VN", "D32", "D33", "D25", "D14", "D12", "D13", "D23",
                           "TX0", "RX0", "D19", "D5", "TX2", "RX2", "D4", "D2", "D15"]}
    used = {"D34": "VOUT_S", "D35": "VIN_S", "D18": "PWM", "D27": "TRIP_N", "D26": "OVP_N",
            "D21": "SDA", "D22": "SCL", "3V3": "3V3", "VIN": "5V_ESP"}
    esp.update(used)
    esp["GND"] = "AGND"
    s.place("U1", f"{PROJ}:ESP32_DevKit_V1_30pin", "ESP32 DevKit V1", FP_ESP, 140, 129, esp)
    for k in used:
        LP("U1", k)
    for num in ("14", "29"):
        LP("U1", num)

    # =========================================================
    # 9. CATATAN
    # =========================================================
    s.box(182, 112, 229, 146, "CATATAN")
    s.text("1. Cocokkan urutan pin DevKit dan modul INA226\n"
           "   dengan board yang dibeli.\n"
           "2. Footprint ESP32: 2x15 pin, jarak baris 25.4 mm (ukur!).\n"
           "3. Footprint L1, C1 dari modul XL6019: ukur ulang.\n"
           "4. Hot loop Q1-D2-C3..C6-RS1 sependek mungkin.\n"
           "5. Kelvin: R8 dan R10 ke kaki RS1, terpisah dari jalur daya.\n"
           "6. Tanpa tembaga di bawah antena ESP32.\n"
           "7. Uji open-loop SELALU dengan beban resistif.",
           184, 118)
    return s
