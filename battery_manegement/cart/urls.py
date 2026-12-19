from django.urls import path # type: ignore
from .views import AddToCartView, CartListView, DeleteCartItemView, UpdateCartItemView

urlpatterns = [
    path('cart/add/', AddToCartView.as_view()),
    path('cart/list/', CartListView.as_view()),
    path('cart/update/', UpdateCartItemView.as_view(), name='cart-update'),
    path('cart/delete/', DeleteCartItemView.as_view(), name='delete-cart-item') # type: ignore
]