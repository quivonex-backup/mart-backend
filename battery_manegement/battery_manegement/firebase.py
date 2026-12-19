# import firebase_admin

# from firebase_admin import credentials, messaging
# from django.conf import settings

# from accounts.models import FCMToken


# if not firebase_admin._apps:

#     cred = credentials.Certificate(
#         str(settings.FIREBASE_CREDENTIALS)
#     )

#     firebase_admin.initialize_app(cred)


# def send_fcm_notification(user, title, body, data=None):

#     try:

#         fcm_token_obj = FCMToken.objects.filter(
#             user=user,
#             is_active=True
#         ).first()

#         if not fcm_token_obj:
#             print("FCM Token not found for user:", user.username)
#             return False

#         message = messaging.Message(
#             notification=messaging.Notification(
#                 title=title,
#                 body=body,
#             ),
#             data={
#                 str(key): str(value)
#                 for key, value in (data or {}).items()
#             },
#             token=fcm_token_obj.token,
#         )

#         response = messaging.send(message)

#         print("FCM notification sent:", response)

#         return True

#     except Exception as e:

#         print("FCM Notification Error:", str(e))
#         return False

import logging

import firebase_admin
from firebase_admin import credentials, messaging

from django.conf import settings

from accounts.models import FCMToken


logger = logging.getLogger(__name__)


# ==================================================
# 1. INITIALIZE FIREBASE
# ==================================================

def initialize_firebase():

    try:
        return firebase_admin.get_app()

    except ValueError:

        cred = credentials.Certificate(
            str(settings.FIREBASE_CREDENTIALS)
        )

        return firebase_admin.initialize_app(cred)


# ==================================================
# 2. SEND FCM NOTIFICATION
# ==================================================

def send_fcm_notification(user, title, body, data=None):

    try:

        if not user:
            logger.warning("FCM user not provided.")
            return False

        fcm_token_obj = FCMToken.objects.filter(
            user=user,
            is_active=True
        ).first()

        if not fcm_token_obj:

            logger.warning(
                "FCM token not found for user ID: %s",
                user.id
            )

            return False

        if not fcm_token_obj.token:

            logger.warning(
                "FCM token is empty for user ID: %s",
                user.id
            )

            return False

        initialize_firebase()

        message = messaging.Message(

            notification=messaging.Notification(
                title=str(title),
                body=str(body)
            ),

            data={
                str(key): str(value)
                for key, value in (data or {}).items()
                if value is not None
            },

            token=fcm_token_obj.token
        )

        response = messaging.send(message)

        logger.info(
            "FCM notification sent successfully. "
            "User ID: %s, Response: %s",
            user.id,
            response
        )

        return True

    except messaging.UnregisteredError:

        FCMToken.objects.filter(
            pk=fcm_token_obj.pk,
            token=fcm_token_obj.token
        ).update(is_active=False)

        logger.warning(
            "Invalid FCM token deactivated for user ID: %s",
            user.id
        )

        return False

    except Exception:

        logger.exception(
            "FCM notification failed for user ID: %s",
            getattr(user, "id", None)
        )

        return False


# ==================================================
# 3. SEND NEW ORDER NOTIFICATION TO COMPANY
# ==================================================

def send_company_order_notification(company, order):

    try:

        if not company or not company.user_id:

            logger.warning(
                "Company user not found for order ID: %s",
                order.id
            )

            return False

        company_user = company.user

        title = "New Order Received!"

        body = (
            f"New order received for {order.product.name}. "
            f"Quantity: {order.quantity}. "
            f"Order No: {order.order_number}"
        )

        data = {

            "type": "NEW_ORDER",

            "order_id": str(order.id),

            "order_number": str(order.order_number),

            "company_id": str(company.id),

            "product_id": str(order.product.id),

            "quantity": str(order.quantity),

            "payment_method": str(order.payment_method),

            "order_status": str(order.status),

            "screen": "orders"
        }

        return send_fcm_notification(
            user=company_user,
            title=title,
            body=body,
            data=data
        )

    except Exception:

        logger.exception(
            "Company order notification failed for order ID: %s",
            getattr(order, "id", None)
        )

        return False