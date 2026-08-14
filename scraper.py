import requests
import time
import json
import csv
import os
import logging


class GoodsScraper:
    def __init__(self):
        self.base_url = "http://hz.yugaojun.cn"
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 15_0 like Mac OS X) "
                          "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/15.0 "
                          "Mobile/15E148 Safari/604.1"
        })

    def get_categories(self):
        url = f"{self.base_url}/web/gettaglist.php"
        try:
            resp = self.session.get(url, timeout=30)
            data = resp.json()
            if data.get("code") == "200":
                return data.get("data", [])
            logging.warning("获取分类返回异常code: %s", data.get("code"))
        except (requests.RequestException, json.JSONDecodeError) as e:
            logging.error("获取分类请求失败: %s", e)
        return []

    def get_goods_by_category(self, category_name):
        url = f"{self.base_url}/web/getzhubolist.php"
        try:
            resp = self.session.get(url, params={"anchorId": category_name}, timeout=30)
            data = resp.json()
            if data.get("code") == "200":
                return data.get("data", [])
            logging.warning("获取商品返回异常code: %s category: %s", data.get("code"), category_name)
        except (requests.RequestException, json.JSONDecodeError) as e:
            logging.error("获取商品请求失败 category=%s: %s", category_name, e)
        return []

    def extract_goods_info(self, goods_list, category_name):
        result = []
        for item in goods_list:
            result.append({
                "分类": category_name,
                "商品标题": item.get("name", ""),
                "图片链接": item.get("picUrl", ""),
                "淘口令": item.get("word", ""),
                "跳转链接": item.get("jumpLink", ""),
                "微博短链": item.get("wbShortUrl", ""),
            })
        return result

    def save_by_category(self, goods_info, output_dir, category_name):
        os.makedirs(output_dir, exist_ok=True)
        safe_name = self.sanitize_filename(category_name)

        csv_path = os.path.join(output_dir, f"{safe_name}.csv")
        if goods_info:
            with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
                writer = csv.DictWriter(f, fieldnames=goods_info[0].keys())
                writer.writeheader()
                writer.writerows(goods_info)

        json_path = os.path.join(output_dir, f"{safe_name}.json")
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(goods_info, f, ensure_ascii=False, indent=2)

        return {"csv": csv_path, "json": json_path}

    @staticmethod
    def sanitize_filename(name):
        invalid_chars = r'\/:*?"<>|'
        for c in invalid_chars:
            name = name.replace(c, "_")
        return name

    def run(self, output_dir=None, callback=None):
        if output_dir is None:
            ts = time.strftime("%Y%m%d_%H%M%S")
            output_dir = os.path.join("output", ts)

        categories = self.get_categories()
        if not categories:
            logging.warning("未获取到分类数据")
            return {"output_dir": output_dir, "total": 0, "categories": 0}

        if callback:
            callback("categories", categories)

        all_data = []
        for cat in categories:
            cat_name = cat["name"]
            goods = self.get_goods_by_category(cat_name)
            info = self.extract_goods_info(goods, cat_name)
            paths = self.save_by_category(info, output_dir, cat_name)
            all_data.extend(info)
            if callback:
                callback("goods", {"category": cat_name, "count": len(info), "paths": paths})
            time.sleep(0.5)

        return {"output_dir": output_dir, "total": len(all_data), "categories": len(categories)}
