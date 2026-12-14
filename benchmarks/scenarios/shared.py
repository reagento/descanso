from dataclasses import replace

from clients.api import CONTENT_TYPE_HEADER, JSON_CONTENT_TYPE, Item
from clients.models import item_values
from runner.scenario import Scenario, json_scenario


def repeated_tags(count: int) -> Scenario:
    items: list[Item] = [
        {"id": index, "name": f"Item {index}"} for index in range(1, count + 1)
    ]
    return json_scenario(
        name=f"2 tags, {count} items",
        setup="tags = ['office', 'sale']",
        call="list_items(tag=tags)",
        expected=items,
    )


def shared_scenarios() -> tuple[Scenario, ...]:
    item: Item = {"id": 42, "name": "Pen"}
    large_list = repeated_tags(100)
    return (
        json_scenario(
            name="Path parameter",
            call="get_item_by_id(42)",
            expected=item,
        ),
        Scenario(
            name="Raw Content-Type",
            call="get_raw_content_type(42)",
            response_call=f'get_response(42).headers["{CONTENT_TYPE_HEADER}"]',
            response_body=b"",
            expected=JSON_CONTENT_TYPE,
            exclude_clients=("pydantic-client",),
        ),
        json_scenario(
            name="20/30 query params",
            call="""get_item(
                42,
                limit=10,
                locale="en",
                currency="USD",
                region="us",
                channel="web",
                fields="id,name",
                customer_group="standard",
                warehouse="nyc",
                revision=3,
                image_size=256,
                fallback_locale="fr",
                timezone="UTC",
                market="us",
                partner="direct",
                tax_region="NY",
                price_list="retail",
                unit="piece",
                include="stock",
                exclude="reviews",
                inventory_status="available",
            )""",
            expected=item,
        ),
        repeated_tags(2),
        large_list,
        replace(
            large_list,
            name="2 tags, 100 models",
            call="list_item_models(tag=tags)",
            model_values=item_values,
        ),
    )
