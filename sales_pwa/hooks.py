app_name = "sales_pwa"
app_title = "Sales & Debt PWA"
app_publisher = "Your Company"
app_description = "Mobile/iPad/Web PWA for Quick Sales and FIFO Debt Management connected to ERPNext"
app_email = "admin@example.com"
app_license = "mit"

# Định tuyến mọi request bắt đầu bằng /sales-app về trang PWA (www/sales-app.html)
# giúp Vue Router / History mode hoạt động mượt mà khi F5 tải lại trang.
website_route_rules = [
    {"from_route": "/sales-app/<path:app_path>", "to_route": "sales-app"},
    {"from_route": "/sales-app", "to_route": "sales-app"},
]

# Đảm bảo file manifest.json và service worker không bị cache quá lâu
# và phục vụ đúng header cho PWA trên iOS/Android.