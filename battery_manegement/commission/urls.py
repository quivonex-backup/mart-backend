from django.urls import path

from .views import (

MarketingPartnerOrderCommissionAPIView,
ShiprocketDeliveryWebhookAPIView,
MarketingPartnerWalletDetailsAPIView
)
urlpatterns = [
    
    path("shiprocket/delivery-webhook/", ShiprocketDeliveryWebhookAPIView.as_view(), name="shiprocket-delivery-webhook"),
    path("marketing-partner/order-commission/",MarketingPartnerOrderCommissionAPIView.as_view(),name="marketing-partner-order-commission"),    
    path("marketing-partner/wallet/", MarketingPartnerWalletDetailsAPIView.as_view(), name="marketing-partner-wallet"),
    
]