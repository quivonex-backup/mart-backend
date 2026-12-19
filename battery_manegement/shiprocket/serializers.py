from rest_framework import serializers
from .models import Shipment


class ShipmentListSerializer(serializers.ModelSerializer):
    order_number = serializers.CharField(
        source="order.order_number",
        read_only=True
    )

    class Meta:
        model = Shipment
        fields = [
            "id",
            "order",
            "order_number",
            "shiprocket_order_id",
            "shipment_id",
            "awb_code",
            "courier_company",
            "tracking_url",
            "shipping_charge",
            "label_url",
            "pickup_request_id",
            "pickup_status",
            "tracking_data",
            "manifest_url",
            "status",
            "created_at",
            "updated_at",
        ]
        
        
from rest_framework import serializers

from .models import PackingVideo


class PackingVideoSerializer(serializers.ModelSerializer):

    class Meta:
        model = PackingVideo
        fields = [
            "id",
            "order",
            "uploaded_by",
            "s3_video",
        ]

        read_only_fields = [
            "id",
            "uploaded_by",
        ]        
        
        
from rest_framework import serializers
from .models import ReplaceOrder


class ReplaceOrderListSerializer(serializers.ModelSerializer):

    original_order_number = serializers.CharField(
        source="original_order.order_number",
        read_only=True
    )

    replacement_order_number = serializers.CharField(
        source="replacement_order.order_number",
        read_only=True,
        allow_null=True
    )

    product_name = serializers.CharField(
        source="original_order.product.name",
        read_only=True
    )

    reason_display = serializers.CharField(
        source="get_reason_display",
        read_only=True
    )

    status_display = serializers.CharField(
        source="get_status_display",
        read_only=True
    )

    class Meta:
        model = ReplaceOrder

        fields = [
            "id",
            "replace_number",
            "original_order",
            "original_order_number",
            "replacement_order",
            "replacement_order_number",
            "product_name",
            "quantity",
            "reason",
            "reason_display",
            "reason_note",
            "video_url",
            "status",
            "status_display",
            "admin_note",
            "created_at",
            "updated_at",
        ]

        read_only_fields = fields        