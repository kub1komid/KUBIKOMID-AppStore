# Status pengujian V1.0

11 modul regresi native lulus: Admin Edit/Hapus, fitur lanjutan, notifikasi approval,
branding PDF, OCR (mock endpoint), katalog, Docker management native, import lock,
bukti dan WhatsApp (mock), server, serta setup Store Edition. JavaScript syntax dan
YAML workflow juga diperiksa.

Setup Store diuji dengan server HTTP nyata, kode 32 karakter privat, akses salah ditolak,
kode sekali pakai, akun bertahan setelah restart, tidak ada reset database korup, dan
lock mencegah dua instance Store menulis volume yang sama.

Build image Docker nyata, kompatibilitas CasaOS, pengujian arm64, WhatsApp live dan
publikasi GitHub/Docker Hub belum dijalankan dalam lingkungan ini (daemon Docker tidak
tersedia; akun Docker Hub belum dibuat). Workflow GitHub Actions telah menyiapkan
validasi Compose dan smoke test Docker nyata sebelum publikasi. UAT pada CasaOS
pengguna tetap diperlukan.
