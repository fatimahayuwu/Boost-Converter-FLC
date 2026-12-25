BOOST CONVERTER GUI PACKAGE

Isi:
- BoostGUI_Firmware.ino : firmware ESP32 DevKit V1 (Arduino-ESP32 Core 3.x)
- InaData.h              : definisi tipe data INA219 (wajib satu folder dengan .ino)
- boost_gui.py           : GUI Python (Tkinter + Matplotlib + PySerial)

Instalasi GUI:
    py -m pip install pyserial matplotlib

Penggunaan:
1. Pastikan Arduino Serial Monitor ditutup.
2. Buka BoostGUI_Firmware.ino di Arduino IDE.
3. Pilih ESP32 DevKit V1 dan Arduino-ESP32 Core 3.x, lalu upload.
4. Jalankan:
       py boost_gui.py
5. Pilih COM port, klik Connect.
6. Atur target, Kp, Ki, Kf, lalu pilih START PI atau START PI + FUZZY.
7. Tekan STOP atau ESC untuk menghentikan PWM.
8. Klik Mulai simpan CSV untuk merekam data.

Protokol serial:
- r<volt>   : target 6..12 V
- kp<nilai> : Kp 0..0.05
- ki<nilai> : Ki 0..100
- kf<nilai> : bobot fuzzy 0..0.1
- p         : mulai PI + anti-windup
- h         : mulai PI + fuzzy
- f         : mulai fuzzy
- s         : STOP
- c         : reset fault (hanya jika penyebab fault sudah hilang)
- d         : status

PENTING:
- Tidak ada timeout ARM 10 detik. Mode berjalan kontinu sampai STOP atau proteksi trip.
- Proteksi software INA219, VIN, VOUT, hardware OVP/OCP, dan NO_RISE tetap aktif.
- STOP hanya mematikan PWM. Jalur daya pasif masih dapat menghubungkan input dan output;
  untuk isolasi, matikan PSU.
- Firmware ini belum divalidasi di perangkat keras. Lakukan uji awal dengan current limit PSU
  yang konservatif, beban 220 ohm yang sesuai daya, dan pantau VOUT/arus. Jangan tinggalkan
  rangkaian tanpa pengawasan. Jika proteksi trip, jangan menaikkan batas atau menonaktifkan proteksi.
