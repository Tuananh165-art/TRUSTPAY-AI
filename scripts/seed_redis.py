import asyncio
import os
import json
from dotenv import load_dotenv

load_dotenv(".env")
from app.storage.cache import VersionedCache

async def seed_redis():
    redis_url = os.getenv("REDIS_URL")
    print(f"Connecting to Redis: {redis_url[:30]}...")
    cache = VersionedCache(redis_url)
    
    # 1. Seed FAQ cache for Tenant A
    faq_items = [
        ("chinh_sach_doi_tra", {"title": "Chính sách đổi trả Shop TechVN", "content": "Đổi trả trong 7 ngày nếu có lỗi kỹ thuật từ nhà sản xuất."}),
        ("han_muc_chi_tieu", {"title": "Quy định hạn mức", "content": "Hạn mức tối đa mỗi giao dịch là 1.500.000 VND đối với tài khoản cá nhân."}),
        ("quy_trinh_xac_nhan", {"title": "Quy trình thanh toán", "content": "Mọi khoản thanh toán phải được người dùng xác nhận trực tiếp qua Guardian Trusted UI."}),
    ]
    for key, val in faq_items:
        await cache.set(
            ns="faq",
            tenant_id="tenant-a",
            scope="public",
            locale="vi",
            payload_or_hash=key,
            value=val,
            ttl_seconds=3600,
        )
        print(f"Cached FAQ: {key}")

    # 2. Seed Retrieval cache for common queries
    queries = [
        ("ban_phim_co", {"intent": "shopping", "query": "bàn phím cơ", "results_count": 2}),
        ("so_du_ngan_sach", {"intent": "finance", "query": "kiểm tra ngân sách", "status": "active"}),
        ("nhac_lich", {"intent": "personal", "query": "lên lịch nhắc việc", "timezone": "Asia/Ho_Chi_Minh"}),
    ]
    for q, res in queries:
        await cache.set(
            ns="retrieval",
            tenant_id="tenant-a",
            scope="public",
            locale="vi",
            payload_or_hash=q,
            value=res,
            ttl_seconds=1800,
        )
        print(f"Cached Retrieval query: {q}")

    print("\nRedis Cache seeding COMPLETE! Metrics:", cache.metrics)

if __name__ == "__main__":
    asyncio.run(seed_redis())
