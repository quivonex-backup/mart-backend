from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from django.utils import timezone
from rest_framework_simplejwt.tokens import RefreshToken
from django.contrib.auth import get_user_model
from rest_framework.permissions import IsAuthenticated
from .models import EmailOTP
from .serializers import UserListSerializer, UserRegisterSerializer, UserProfileSerializer
from .utils import generate_otp, send_otp_email
from django.core.mail import send_mail
from django.conf import settings
User = get_user_model()
from django.core.mail import EmailMultiAlternatives
from django.db import transaction
from rest_framework.permissions import IsAuthenticated

# 🔹 1. SEND OTP
# 🔹 1. SEND OTP
class SendOTPView(APIView):

    def post(self, request):

        email = request.data.get("email")

        if not email:
            return Response(
                {"error": "Email required"},
                status=400
            )

        # Check user
        user = User.objects.filter(email=email).first()

        # Email already verified
        if user and user.is_email_verified:
            return Response(
                {
                    "success": False,
                    "error": "Email is already verified"
                },
                status=400
            )

        # Generate OTP
        otp = generate_otp()

        # Create / Update OTP
        EmailOTP.objects.update_or_create(
            email=email,
            defaults={
                "otp": otp,
                "is_verified": False,
                "created_at": timezone.now()
            }
        )

        # Send OTP
        send_otp_email(email, otp)

        return Response(
            {
                "success": True,
                "message": "OTP sent successfully"
            },
            status=200
        )

class VerifyOTPView(APIView):
    def post(self, request):
        email = request.data.get("email")
        otp = request.data.get("otp")

        if not email or not otp:
            return Response(
                {"error": "Email and OTP are required"},
                status=400
            )

        otp_obj = EmailOTP.objects.filter(email=email).first()

        if not otp_obj:
            return Response(
                {"error": "OTP not found"},
                status=400
            )

        # Already verified check
        if otp_obj.is_verified:
            return Response(
                {"error": "Email is already verified"},
                status=400
            )

        if otp_obj.is_expired():
            return Response(
                {"error": "OTP expired"},
                status=400
            )

        if otp_obj.otp != otp:
            return Response(
                {"error": "Invalid OTP"},
                status=400
            )

        otp_obj.is_verified = True
        otp_obj.save()

        return Response(
            {"message": "OTP verified successfully"},
            status=200
        )

class RegisterUserView(APIView):

    def post(self, request):

        email = request.data.get("email")
        password = request.data.get("password")

        # =====================================================
        # CHECK EMAIL
        # =====================================================

        if not email:
            return Response(
                {
                    "success": False,
                    "message": "Email is required"
                },
                status=400
            )

        email = email.strip().lower()

        # =====================================================
        # CHECK PASSWORD
        # =====================================================

        if not password:
            return Response(
                {
                    "success": False,
                    "message": "Password is required"
                },
                status=400
            )

        # =====================================================
        # CHECK EMAIL VERIFICATION
        # =====================================================

        otp_obj = EmailOTP.objects.filter(
            email=email,
            is_verified=True
        ).first()

        if not otp_obj:
            return Response(
                {
                    "success": False,
                    "message": "Email not verified"
                },
                status=400
            )

        # =====================================================
        # SERIALIZER
        # =====================================================

        serializer = UserRegisterSerializer(data=request.data)

        if not serializer.is_valid():
            return Response(
                {
                    "success": False,
                    "errors": serializer.errors
                },
                status=400
            )

        try:

            # =================================================
            # CREATE USER
            # =================================================

            user = serializer.save()

            # =================================================
            # USERNAME
            # =================================================

            username = getattr(user, "username", None) or email

            name = getattr(user, "name", None) or "User"

            # =================================================
            # WELCOME EMAIL SUBJECT
            # =================================================

            subject = "Welcome to QNX Mart 🎉"

            # =================================================
            # PLAIN TEXT EMAIL
            # =================================================

            text_content = f"""
Hello {name},

Welcome to QNX Mart! 🎉

Your account has been successfully registered.

Your login details are:

Username: {username}
Email: {email}
Password: {password}

You can now login to your QNX Mart account.

Please keep your login credentials safe and do not share your password with anyone.

Login:
https://qnxmartb2b.com

Thank you for joining QNX Mart.

Best Regards,
QNX Mart Team
QNX Mart B2B
"""

            # =================================================
            # HTML EMAIL
            # =================================================

            html_content = f"""
<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Welcome to QNX Mart</title>
</head>

<body style="
    margin:0;
    padding:0;
    background:#f4f6f8;
    font-family:Arial,Helvetica,sans-serif;
">

<table width="100%" cellpadding="0" cellspacing="0" border="0"
       style="background:#f4f6f8;padding:30px 10px;">

    <tr>
        <td align="center">

            <!-- Main Container -->
            <table width="600" cellpadding="0" cellspacing="0" border="0"
                   style="
                       max-width:600px;
                       width:100%;
                       background:#ffffff;
                       border-radius:12px;
                       overflow:hidden;
                   ">

                <!-- HEADER -->
                <tr>
                    <td style="
                        background:#303f9f;
                        padding:30px;
                        text-align:center;
                    ">

                        <h1 style="
                            margin:0;
                            color:#ffffff;
                            font-size:30px;
                        ">
                            QNX Mart
                        </h1>

                        <p style="
                            margin:8px 0 0;
                            color:#e8eaf6;
                            font-size:14px;
                        ">
                            QNX Mart B2B
                        </p>

                    </td>
                </tr>


                <!-- CONTENT -->
                <tr>
                    <td style="padding:35px 30px;">

                        <h2 style="
                            margin-top:0;
                            color:#222222;
                            font-size:23px;
                        ">
                            Welcome {name}! 🎉
                        </h2>


                        <p style="
                            font-size:15px;
                            line-height:1.7;
                            color:#555555;
                        ">
                            Thank you for registering with
                            <strong>QNX Mart</strong>.
                        </p>


                        <p style="
                            font-size:15px;
                            line-height:1.7;
                            color:#555555;
                        ">
                            Your account has been successfully created.
                            You can now login and start using your
                            QNX Mart account.
                        </p>


                        <!-- LOGIN DETAILS BOX -->

                        <table width="100%"
                               cellpadding="0"
                               cellspacing="0"
                               border="0"
                               style="
                                   background:#f5f7ff;
                                   border:1px solid #e0e4ff;
                                   border-radius:8px;
                                   margin:25px 0;
                               ">

                            <tr>
                                <td style="padding:22px;">

                                    <h3 style="
                                        margin-top:0;
                                        color:#303f9f;
                                        font-size:18px;
                                    ">
                                        Your Login Details
                                    </h3>


                                    <p style="
                                        margin:12px 0;
                                        color:#444444;
                                        font-size:14px;
                                    ">
                                        <strong>Username:</strong>
                                        {username}
                                    </p>


                                    <p style="
                                        margin:12px 0;
                                        color:#444444;
                                        font-size:14px;
                                    ">
                                        <strong>Email:</strong>
                                        {email}
                                    </p>


                                    <p style="
                                        margin:12px 0;
                                        color:#444444;
                                        font-size:14px;
                                    ">
                                        <strong>Password:</strong>
                                        {password}
                                    </p>

                                </td>
                            </tr>

                        </table>


                        <!-- LOGIN BUTTON -->

                        <div style="
                            text-align:center;
                            margin:30px 0;
                        ">

                            <a href="https://qnxmartb2b.com"
                               style="
                                   display:inline-block;
                                   background:#303f9f;
                                   color:#ffffff;
                                   text-decoration:none;
                                   padding:14px 30px;
                                   border-radius:6px;
                                   font-size:15px;
                                   font-weight:bold;
                               ">
                                Login to QNX Mart
                            </a>

                        </div>


                        <p style="
                            font-size:13px;
                            line-height:1.6;
                            color:#777777;
                        ">
                            Please keep your login credentials safe
                            and do not share your password with anyone.
                        </p>


                        <p style="
                            font-size:15px;
                            line-height:1.6;
                            color:#555555;
                        ">
                            Thank you for joining QNX Mart.
                        </p>


                        <p style="
                            font-size:14px;
                            line-height:1.6;
                            color:#555555;
                        ">
                            Best Regards,<br>
                            <strong>QNX Mart Team</strong><br>
                            QNX Mart B2B
                        </p>

                    </td>
                </tr>


                <!-- FOOTER -->

                <tr>
                    <td style="
                        background:#f5f5f5;
                        padding:20px;
                        text-align:center;
                    ">

                        <p style="
                            margin:0;
                            font-size:12px;
                            color:#888888;
                        ">
                            © QNX Mart B2B. All rights reserved.
                        </p>

                        <p style="
                            margin:8px 0 0;
                            font-size:12px;
                        ">
                            <a href="https://qnxmartb2b.com"
                               style="
                                   color:#303f9f;
                                   text-decoration:none;
                               ">
                                qnxmartb2b.com
                            </a>
                        </p>

                    </td>
                </tr>

            </table>

        </td>
    </tr>

</table>

</body>
</html>
"""

            # =================================================
            # SEND EMAIL
            # =================================================

            email_message = EmailMultiAlternatives(
                subject=subject,
                body=text_content,
                from_email=settings.DEFAULT_FROM_EMAIL,
                to=[email],
                headers={
                    "Reply-To": settings.EMAIL_HOST_USER
                }
            )

            email_message.attach_alternative(
                html_content,
                "text/html"
            )

            email_message.send(
                fail_silently=False
            )

            # =================================================
            # DELETE OTP AFTER EMAIL SUCCESS
            # =================================================

            otp_obj.delete()

            # =================================================
            # SUCCESS
            # =================================================

            return Response(
                {
                    "success": True,
                    "message": "User registered successfully and welcome email sent."
                },
                status=201
            )

        except Exception as e:

            print("EMAIL / REGISTER ERROR:", str(e))

            return Response(
                {
                    "success": False,
                    "message": "User registration failed while sending email.",
                    "error": str(e)
                },
                status=500
            )
# # 🔹 4. LOGIN (NO SERIALIZER)
# class LoginView(APIView):
#     def post(self, request):
#         username = request.data.get("username")
#         password = request.data.get("password")
#         role_name = request.data.get("role")   # optional

#         if not username or not password:
#             return Response(
#                 {"error": "Username and password required"},
#                 status=400
#             )

#         user = User.objects.filter(username__iexact=username).first()

#         if not user or not user.check_password(password):
#             return Response(
#                 {"error": "Invalid credentials"},
#                 status=400
#             )

#         if not user.is_email_verified:
#             return Response(
#                 {"error": "Email not verified"},
#                 status=400
#             )

#         # role दिला असेल तरच check कर
#         if user.role and role_name and user.role.role_name != role_name:
#             return Response(
#                 {"error": "Invalid role selected"},
#                 status=403
#             )

#         refresh = RefreshToken.for_user(user)

#         return Response({
#             "message": "Login successful",
#             "access_token": str(refresh.access_token),
#             "refresh_token": str(refresh),
#             "user": {
#                 "id": user.id,
#                 "username": user.username,
#                 "email": user.email,
#                 "role": user.role.role_name if user.role else None
#             }
#         })

# from django.contrib.auth import get_user_model
# from django.db.models import Q
# from rest_framework.views import APIView
# from rest_framework.response import Response
# from rest_framework_simplejwt.tokens import RefreshToken

# User = get_user_model()    
    
# class LoginView(APIView):

#     def post(self, request):

#         username = request.data.get("username", "").strip()
#         password = request.data.get("password", "")
#         role_name = request.data.get("role")

#         if not username or not password:
#             return Response(
#                 {"error": "Username/email and password required"},
#                 status=400
#             )

#         # Username किंवा Email ने user शोधा
#         user = User.objects.filter(
#             Q(username__iexact=username) |
#             Q(email__iexact=username)
#         ).first()

#         if not user or not user.check_password(password):
#             return Response(
#                 {"error": "Invalid username/email or password"},
#                 status=400
#             )

#         # Email verification
#         if not user.is_email_verified:
#             return Response(
#                 {"error": "Email not verified"},
#                 status=400
#             )

#         # Role validation
#         if user.role and role_name and user.role.role_name != role_name:
#             return Response(
#                 {"error": "Invalid role selected"},
#                 status=403
#             )

#         refresh = RefreshToken.for_user(user)

#         return Response({
#             "message": "Login successful",
#             "access_token": str(refresh.access_token),
#             "refresh_token": str(refresh),

#             "user": {
#                 "id": user.id,
#                 "username": user.username,
#                 "email": user.email,
#                 "role": user.role.role_name if user.role else None
#             }
#         })

from django.contrib.auth import get_user_model
from django.db.models import Q

from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from rest_framework_simplejwt.tokens import RefreshToken

from accounts.models import FCMToken


User = get_user_model()


class LoginView(APIView):

    def post(self, request):

        username = request.data.get("username", "").strip()
        password = request.data.get("password", "")
        role_name = request.data.get("role")

        # FCM Token
        fcm_token = request.data.get("fcm_token")

        # --------------------------------------------------
        # Username / Password Validation
        # --------------------------------------------------

        if not username or not password:
            return Response(
                {
                    "error": "Username/email and password required"
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # --------------------------------------------------
        # Find User by Username or Email
        # --------------------------------------------------

        user = User.objects.filter(
            Q(username__iexact=username) |
            Q(email__iexact=username)
        ).first()

        if not user or not user.check_password(password):
            return Response(
                {
                    "error": "Invalid username/email or password"
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # --------------------------------------------------
        # Email Verification
        # --------------------------------------------------

        if not user.is_email_verified:
            return Response(
                {
                    "error": "Email not verified"
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # --------------------------------------------------
        # Role Validation
        # --------------------------------------------------

        if (
            user.role
            and role_name
            and user.role.role_name != role_name
        ):
            return Response(
                {
                    "error": "Invalid role selected"
                },
                status=status.HTTP_403_FORBIDDEN
            )

        # --------------------------------------------------
        # Generate JWT Tokens
        # --------------------------------------------------

        refresh = RefreshToken.for_user(user)

        # --------------------------------------------------
        # Save / Update FCM Token
        # --------------------------------------------------

        fcm_token_saved = False

        if fcm_token:

            FCMToken.objects.update_or_create(
                user=user,
                defaults={
                    "token": fcm_token,
                    "device_type": "web",
                    "is_active": True
                }
            )

            fcm_token_saved = True

        # --------------------------------------------------
        # Login Response
        # --------------------------------------------------

        return Response(
            {
                "message": "Login successful",

                "access_token": str(
                    refresh.access_token
                ),

                "refresh_token": str(
                    refresh
                ),

                "fcm_token_saved": fcm_token_saved,

                "user": {
                    "id": user.id,
                    "username": user.username,
                    "email": user.email,
                    "role": (
                        user.role.role_name
                        if user.role
                        else None
                    )
                }
            },
            status=status.HTTP_200_OK
        )
from rest_framework_simplejwt.exceptions import TokenError        
class RefreshTokenAPIView(APIView):

    def post(self, request):

        refresh_token = request.data.get("refresh_token")

        # -----------------------------------------
        # Refresh Token Validation
        # -----------------------------------------

        if not refresh_token:
            return Response(
                {
                    "success": False,
                    "message": "refresh_token is required."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # -----------------------------------------
        # Generate New Access Token
        # -----------------------------------------

        try:

            refresh = RefreshToken(refresh_token)

            access_token = refresh.access_token

            return Response(
                {
                    "success": True,
                    "message": "Access token refreshed successfully.",
                    "access_token": str(access_token)
                },
                status=status.HTTP_200_OK
            )

        except TokenError:

            return Response(
                {
                    "success": False,
                    "message": "Invalid or expired refresh token."
                },
                status=status.HTTP_401_UNAUTHORIZED
            )

        except Exception as e:

            return Response(
                {
                    "success": False,
                    "message": "Something went wrong.",
                    "error": str(e)
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )        
        
class ForgotPasswordSendOTPView(APIView):
    def post(self, request):
        email = request.data.get("email")

        if not email:
            return Response({"error": "Email required"}, status=400)

        user = User.objects.filter(email__iexact=email).first()

        if not user:
            return Response({"error": "User not found"}, status=404)

        otp = generate_otp()

        EmailOTP.objects.update_or_create(
            email=email,
            defaults={
                "otp": otp,
                "is_verified": False,
                "created_at": timezone.now()
            }
        )

        send_otp_email(email, otp)

        return Response({"message": "OTP sent successfully"})



class ForgotPasswordVerifyOTPView(APIView):
    def post(self, request):
        email = request.data.get("email")
        otp = request.data.get("otp")

        otp_obj = EmailOTP.objects.filter(email=email).first()

        if not otp_obj:
            return Response({"error": "OTP not found"}, status=400)

        if otp_obj.is_expired():
            return Response({"error": "OTP expired"}, status=400)

        if otp_obj.otp != otp:
            return Response({"error": "Invalid OTP"}, status=400)

        otp_obj.is_verified = True
        otp_obj.save()

        return Response({"message": "OTP verified"})





class ResetPasswordView(APIView):
    def post(self, request):
        email = request.data.get("email")
        password = request.data.get("password")
        confirm_password = request.data.get("confirm_password")

        # Required fields check
        if not email or not password or not confirm_password:
            return Response(
                {"error": "Email, password and confirm password required"},
                status=400
            )

        # Password match check
        if password != confirm_password:
            return Response(
                {"error": "Passwords do not match"},
                status=400
            )

        # OTP verified check
        otp_obj = EmailOTP.objects.filter(email=email, is_verified=True).first()

        if not otp_obj:
            return Response({"error": "OTP not verified"}, status=400)

        # User check
        user = User.objects.filter(email__iexact=email).first()

        if not user:
            return Response({"error": "User not found"}, status=404)

        # Set new password
        user.set_password(password)
        user.save()

        # Cleanup OTP
        otp_obj.delete()

        return Response({"message": "Password reset successful"})
    



from rest_framework.views import APIView
from rest_framework.response import Response
from admin_profile.permissions import IsPlatformAdmin
from rest_framework_simplejwt.authentication import JWTAuthentication

class UserListView(APIView):
    # Lists every user's email, phone and companies: admins only.
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsPlatformAdmin]

    def post(self, request):
        users = User.objects.all().order_by('-id')
        serializer = UserListSerializer(users, many=True)
        return Response({
            "status": "success",
            "data": serializer.data
        })    
        
class UserCountView(APIView):

    def post(self, request):

        user_count = User.objects.count()

        return Response({
            "status": "success",
            "count": user_count
        })        
        
        
class UserProfileView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = UserProfileSerializer(request.user)

        return Response({
            "status": "success",
            "data": serializer.data
        }, status=status.HTTP_200_OK)        

class UserProfileUpdateView(APIView):

    permission_classes = [IsAuthenticated]

    def post(self, request):

        user = request.user

        serializer = UserProfileSerializer(
            user,
            data=request.data,
            partial=True
        )

        if serializer.is_valid():

            serializer.save()

            return Response({
                "status": "success",
                "message": "User profile updated successfully.",
                "data": UserProfileSerializer(user).data
            }, status=status.HTTP_200_OK)

        return Response({
            "status": "error",
            "message": "Profile update failed.",
            "errors": serializer.errors
        }, status=status.HTTP_400_BAD_REQUEST)


# views.py
from rest_framework.permissions import IsAuthenticated
from .models import InstagramReel
from .serializers import InstagramReelSerializer
from rest_framework_simplejwt.authentication import JWTAuthentication # type: ignore

# Create
class CreateInstagramReelAPI(APIView):

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = InstagramReelSerializer(data=request.data)
        if serializer.is_valid():
            serializer.save(user=request.user)
            return Response(
                {
                    "success": True,
                    "message": "Instagram reel created successfully",
                    "data": serializer.data
                },
                status=status.HTTP_201_CREATED
            )
        return Response(
            {
                "success": False,
                "errors": serializer.errors
            },
            status=status.HTTP_400_BAD_REQUEST
        )


# LIST API
class InstagramReelListAPI(APIView):

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):

        reels = InstagramReel.objects.filter(
            user=request.user
        ).order_by("-created_at")

        serializer = InstagramReelSerializer(
            reels,
            many=True
        )

        return Response(
            {
                "success": True,
                "count": reels.count(),
                "data": serializer.data
            },
            status=status.HTTP_200_OK
        )


# LIST API
class InstagramReelListAllAPI(APIView):

    def post(self, request):

        reels = InstagramReel.objects.filter(
            is_active=True
        ).order_by("-created_at")

        serializer = InstagramReelSerializer(
            reels,
            many=True
        )

        return Response(
            {
                "success": True,
                "count": reels.count(),
                "data": serializer.data
            },
            status=status.HTTP_200_OK
        )


# SOFT DELETE API
class SoftDeleteInstagramReelAPI(APIView):

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):

        reel_id = request.data.get("id")

        try:
            reel = InstagramReel.objects.get(
                id=reel_id,
                user=request.user,
                is_active=True
            )

            reel.is_active = False
            reel.save()

            return Response(
                {
                    "success": True,
                    "message": "Instagram reel deleted successfully"
                },
                status=status.HTTP_200_OK
            )

        except InstagramReel.DoesNotExist:

            return Response(
                {
                    "success": False,
                    "message": "Instagram reel not found"
                },
                status=status.HTTP_404_NOT_FOUND
            )


# RESTORE API
class RestoreInstagramReelAPI(APIView):

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):

        reel_id = request.data.get("id")

        try:
            reel = InstagramReel.objects.get(
                id=reel_id,
                user=request.user,
                is_active=False
            )

            reel.is_active = True
            reel.save()

            return Response(
                {
                    "success": True,
                    "message": "Instagram reel restored successfully"
                },
                status=status.HTTP_200_OK
            )

        except InstagramReel.DoesNotExist:

            return Response(
                {
                    "success": False,
                    "message": "Instagram reel not found"
                },
                status=status.HTTP_404_NOT_FOUND
            )
            
            
            
            
            
class DeleteAccountAPIView(APIView):
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    @transaction.atomic
    def post(self, request):
        user = request.user

        password = request.data.get("password")
        reason = request.data.get("reason", "")

        # 1. Validate password
        if not password:
            return Response(
                {
                    "success": False,
                    "message": "Password is required."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        if not user.check_password(password):
            return Response(
                {
                    "success": False,
                    "message": "Incorrect password."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # 2. Delete FCM token
        FCMToken.objects.filter(user=user).delete()

        # 3. Deactivate Instagram reels
        user.instagram_reels.update(is_active=False)

        # 4. Anonymize user
        user.is_active = False
        user.name = "Deleted User"
        user.phone_number = ""
        user.email = f"deleted_{user.pk}@deleted.qnxmart"
        user.username = f"deleted_{user.pk}"
        user.is_email_verified = False

        # 5. Disable password
        user.set_unusable_password()

        # 6. Save account
        user.save()

        return Response(
            {
                "success": True,
                "message": "Your account has been deleted successfully.",
                "data": {
                    "account_deleted": True
                }
            },
            status=status.HTTP_200_OK
        )            
        
        
        
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from rest_framework.permissions import AllowAny
 
from accounts.models import FCMToken
from battery_manegement.firebase import send_fcm_notification
 
 
class TestFCMNotificationAPIView(APIView):
    # Sends a real push notification: admins only.
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsPlatformAdmin]

    def post(self, request):
 
        user_id = request.data.get("user_id")
        title = request.data.get("title")
        body = request.data.get("body")
 
        if not user_id or not title or not body:
            return Response({
                "status": False,
                "message": "user_id, title and body are required."
            }, status=status.HTTP_400_BAD_REQUEST)
 
        try:
            user = User.objects.get(id=user_id)
        except User.DoesNotExist:
            return Response({
                "status": False,
                "message": "User not found."
            }, status=status.HTTP_404_NOT_FOUND)
 
        fcm_token = FCMToken.objects.filter(
            user=user,
            is_active=True
        ).first()
 
        if not fcm_token:
            return Response({
                "status": False,
                "message": "No active FCM token found for this user."
            }, status=status.HTTP_404_NOT_FOUND)
 
        notification_sent = send_fcm_notification(
            user=user,
            title=title,
            body=body,
            data={
                "type": "test_notification",
                "user_id": str(user.id)
            }
        )
 
        if notification_sent:
            return Response({
                "status": True,
                "message": "FCM notification sent successfully.",
                "data": {
                    "user_id": user.id,
                    "title": title,
                    "body": body
                }
            }, status=status.HTTP_200_OK)
 
        return Response({
            "status": False,
            "message": "Failed to send FCM notification."
        }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
         
         
         
