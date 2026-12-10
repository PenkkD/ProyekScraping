from playwright.sync_api import sync_playwright
import pandas as pd
import urllib.parse

kata_kunci = "Kafe di Surabaya"
query_aman = urllib.parse.quote(kata_kunci)

domain = "https://google.com"
jalur = "/maps/search/"
url_target = domain + jalur + query_aman

data_lengkap = []

with sync_playwright() as p:
    browser = p.chromium.launch(headless=False)
    page = browser.new_page()

    print("1. Membuka halaman pencarian Google Maps...")
    page.goto(url_target, timeout=60000)
    page.wait_for_selector('div[role="feed"]', timeout=60000)
    page.wait_for_timeout(3000)

    # Scroll daftar pencarian 3 kali agar terkumpul cukup banyak tempat
    panel_hasil = page.locator('div[role="feed"]')
    for i in range(3):
        panel_hasil.evaluate("el => el.scrollBy(0, 1500)")
        page.wait_for_timeout(2000)

    # Kumpulkan daftar link tempat (ambil 15 teratas untuk sampel portofolio)
    daftar_elemen = page.query_selector_all('a.hfpxzc')
    daftar_link = []
    for el in daftar_elemen[:15]:
        link = el.get_attribute("href")
        if link and link not in daftar_link:
            daftar_link.append(link)

    print(f"2. Berhasil mengumpulkan {len(daftar_link)} link tempat. Mulai mengambil detail...")

    # Buka satu per satu link tempat untuk mengambil Alamat, Rating, dan Nomor Telepon
    for idx, link in enumerate(daftar_link, start=1):
        try:
            page.goto(link, timeout=60000)
            page.wait_for_selector("h1.DUwDvf", timeout=15000)
            page.wait_for_timeout(1500)

            # Ambil Nama Bisnis
            nama = page.locator("h1.DUwDvf").inner_text().strip()

            # Ambil Rating (jika ada)
            rating = "Tidak ada"
            el_rating = page.locator('div.F7nice span[aria-hidden="true"]').first
            if el_rating.count() > 0:
                rating = el_rating.inner_text().strip()

            # Ambil Alamat (tombol dengan atribut data-item-id="address")
            alamat = "Tidak ada"
            el_alamat = page.locator('button[data-item-id="address"]')
            if el_alamat.count() > 0:
                alamat = el_alamat.get_attribute("aria-label").replace("Alamat:", "").replace("Address:", "").strip()

            # Ambil Nomor Telepon (tombol yang mengandung "phone:tel:")
            telepon = "Tidak ada"
            el_telp = page.locator('button[data-item-id^="phone:tel:"]')
            if el_telp.count() > 0:
                telepon = el_telp.get_attribute("aria-label").replace("Telepon:", "").replace("Phone:", "").strip()

            print(f"[{idx}/{len(daftar_link)}] {nama} | Rating: {rating} | Telp: {telepon}")

            data_lengkap.append({
                "Nama Bisnis": nama,
                "Rating": rating,
                "Nomor Telepon": telepon,
                "Alamat Lengkap": alamat,
                "Tautan Google Maps": link
            })
        except Exception as e:
            print(f"[{idx}/{len(daftar_link)}] Gagal memuat salah satu tempat, lanjut ke berikutnya...")

    browser.close()

# Simpan semua detail ke dalam file Excel
if data_lengkap:
    df = pd.DataFrame(data_lengkap)
    df.to_excel("portofolio_gmaps_lengkap.xlsx", index=False)
    print(f"\nSUKSES BESAR! {len(data_lengkap)} data lengkap tersimpan di portofolio_gmaps_lengkap.xlsx")
else:
    print("\nTidak ada data yang berhasil diambil.")
