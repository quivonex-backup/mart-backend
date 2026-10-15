from email.mime import message
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from rest_framework.parsers import MultiPartParser, FormParser

from .services import CSVImportService


class BusinessmanCSVUploadAPIView(APIView):

    parser_classes = [
        MultiPartParser,
        FormParser
    ]

    def post(self, request):

        # ==========================================
        # GET CSV FILE
        # ==========================================

        csv_file = request.FILES.get('csv_file')

        if not csv_file:

            return Response(
                {
                    'success': False,
                    'message': 'csv_file is required.'
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # ==========================================
        # FILE EXTENSION CHECK
        # ==========================================

        if not csv_file.name.lower().endswith('.csv'):

            return Response(
                {
                    'success': False,
                    'message': 'Only CSV files are allowed.'
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # ==========================================
        # CHECK EMPTY FILE
        # ==========================================

        if csv_file.size == 0:

            return Response(
                {
                    'success': False,
                    'message': 'CSV file is empty.'
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # ==========================================
        # IMPORT
        # ==========================================

        result = CSVImportService.import_from_file(
            csv_file,
            batch_size=500,
            chunk_size=5000
        )

        # ==========================================
        # ERROR
        # ==========================================

        if not result.get('success'):

            return Response(
                result,
                status=status.HTTP_400_BAD_REQUEST
            )

        # ==========================================
        # SUCCESS
        # ==========================================

        return Response(
            result,
            status=status.HTTP_201_CREATED
        )
        
        
 
from django.core.mail import EmailMultiAlternatives
from django.conf import settings
from django.utils import timezone

from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status

from .models import Businessman


class BusinessmanEmailSendAPIView(APIView):

    def post(self, request):

        # -----------------------------------------
        # 1. GET REQUEST DATA
        # -----------------------------------------
        limit = request.data.get("limit")
        resend = request.data.get("resend", False)

        subject = request.data.get(
            "subject",
            "QNX Mart सोबत सहभागी व्हा | Grow Your Business Online"
        )

        # -----------------------------------------
        # 2. VALIDATE LIMIT
        # -----------------------------------------
        try:
            limit = int(limit)
        except (TypeError, ValueError):
            return Response(
                {
                    "success": False,
                    "message": "Please provide a valid limit."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        if limit <= 0:
            return Response(
                {
                    "success": False,
                    "message": "Limit must be greater than zero."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # -----------------------------------------
        # 3. CONVERT RESEND TO BOOLEAN
        # -----------------------------------------
        if isinstance(resend, str):
            resend = resend.strip().lower() in (
                "true", "1", "yes"
            )
        else:
            resend = resend is True

        # -----------------------------------------
        # 4. HTML EMAIL TEMPLATE
        # -----------------------------------------
        html_message = """
        <!DOCTYPE html>
        <html lang="mr">
        <head>
            <meta charset="UTF-8">
            <meta name="viewport"
                  content="width=device-width, initial-scale=1.0">
            <title>Join QNX Mart</title>
        </head>

        <body style="
            margin:0;
            padding:0;
            background-color:#f1f5f9;
            font-family:Arial,Helvetica,sans-serif;
        ">

        <table width="100%" cellpadding="0" cellspacing="0"
               role="presentation"
               style="background-color:#f1f5f9;padding:25px 10px;">

            <tr>
                <td align="center">

                    <table width="600" cellpadding="0" cellspacing="0"
                           role="presentation"
                           style="
                               width:100%;
                               max-width:600px;
                               background:#ffffff;
                               border-radius:12px;
                               overflow:hidden;
                           ">

                        <!-- HEADER -->
                        <tr>
                            <td align="center"
                                style="
                                    background:#3525cd;
                                    padding:30px 20px;
                                    color:#ffffff;
                                ">

                                <h1 style="
                                    margin:0;
                                    font-size:30px;
                                    font-weight:bold;
                                ">
                                    QNX Mart
                                </h1>

                                <p style="
                                    margin:10px 0 0;
                                    font-size:15px;
                                    color:#ffffff;
                                ">
                                    Grow Your Business Online
                                </p>

                            </td>
                        </tr>

                        <!-- BODY -->
                        <tr>
                            <td style="
                                padding:30px 25px;
                                color:#334155;
                                font-size:15px;
                                line-height:1.8;
                            ">

                                <h2 style="
                                    color:#1e293b;
                                    font-size:22px;
                                    margin-top:0;
                                ">
                                    नमस्कार व्यावसायिक मित्रांनो!
                                </h2>

                                <p>
                                    आपल्या व्यवसायाला डिजिटल व्यासपीठावर
                                    घेऊन जाण्यासाठी QNX Mart सोबत सहभागी व्हा.
                                </p>

                                <p>
                                    QNX Mart च्या माध्यमातून आपल्या व्यवसायाची
                                    ऑनलाइन उपस्थिती वाढवण्याची आणि नवीन
                                    ग्राहकांपर्यंत पोहोचण्याची संधी मिळवा.
                                </p>

                                <p>
                                    आपली उत्पादने आणि व्यवसाय अधिकाधिक
                                    ग्राहकांपर्यंत पोहोचवण्यासाठी आजच
                                    QNX Mart ला भेट द्या.
                                </p>

                                <!-- BENEFITS -->
                                <table width="100%" cellpadding="0"
                                       cellspacing="0" role="presentation"
                                       style="
                                           background:#f8fafc;
                                           border:1px solid #e2e8f0;
                                           border-radius:8px;
                                           margin:22px 0;
                                       ">

                                    <tr>
                                        <td style="padding:18px;">

                                            <h3 style="
                                                margin:0 0 12px;
                                                color:#3525cd;
                                                font-size:18px;
                                            ">
                                                QNX Mart सोबत सहभागी होण्याचे फायदे
                                            </h3>

                                            <p style="margin:7px 0;">
                                                &#10003; ऑनलाइन व्यवसायाची उपस्थिती
                                            </p>

                                            <p style="margin:7px 0;">
                                                &#10003; नवीन ग्राहकांपर्यंत पोहोचण्याची संधी
                                            </p>

                                            <p style="margin:7px 0;">
                                                &#10003; डिजिटल व्यासपीठावर व्यवसाय वाढवण्याची संधी
                                            </p>

                                        </td>
                                    </tr>

                                </table>

                                <!-- CALL TO ACTION -->
                                <table width="100%" cellpadding="0"
                                       cellspacing="0" role="presentation"
                                       style="
                                           margin:25px 0;
                                           background:#eff6ff;
                                           border-radius:8px;
                                       ">

                                    <tr>
                                        <td align="center"
                                            style="padding:25px 15px;">

                                            <h2 style="
                                                color:#1e3a8a;
                                                font-size:21px;
                                                margin-top:0;
                                            ">
                                                आजच QNX Mart ला भेट द्या!
                                            </h2>

                                            <p style="
                                                color:#475569;
                                                line-height:1.7;
                                            ">
                                                तुमच्या व्यवसायाच्या डिजिटल
                                                प्रवासाची सुरुवात आजच करा.
                                            </p>

                                            <!-- WEBSITE BUTTON -->
                                            <table cellpadding="0"
                                                   cellspacing="0"
                                                   role="presentation"
                                                   style="margin:8px auto;">
                                                <tr>
                                                    <td align="center"
                                                        bgcolor="#1d4ed8"
                                                        style="border-radius:6px;">

                                                        <a href="https://qnxmartb2b.com/"
                                                           target="_blank"
                                                           style="
                                                               display:inline-block;
                                                               background:#1d4ed8;
                                                               color:#ffffff;
                                                               padding:14px 24px;
                                                               text-decoration:none;
                                                               border-radius:6px;
                                                               font-weight:bold;
                                                               font-size:14px;
                                                           ">
                                                            VISIT QNX MART
                                                        </a>

                                                    </td>
                                                </tr>
                                            </table>

                                            <!-- COMPANY INFO BUTTON -->
                                            <table cellpadding="0"
                                                   cellspacing="0"
                                                   role="presentation"
                                                   style="margin:8px auto;">
                                                <tr>
                                                    <td align="center"
                                                        bgcolor="#15803d"
                                                        style="border-radius:6px;">

                                                        <a href="https://qnxmartb2b.com/company_info"
                                                           target="_blank"
                                                           style="
                                                               display:inline-block;
                                                               background:#15803d;
                                                               color:#ffffff;
                                                               padding:14px 24px;
                                                               text-decoration:none;
                                                               border-radius:6px;
                                                               font-weight:bold;
                                                               font-size:14px;
                                                           ">
                                                            ABOUT OUR COMPANY
                                                        </a>

                                                    </td>
                                                </tr>
                                            </table>

                                            <p style="
                                                font-size:13px;
                                                line-height:2;
                                                margin-top:18px;
                                            ">
                                                <a href="https://qnxmartb2b.com/"
                                                   style="
                                                       color:#1d4ed8;
                                                       text-decoration:none;
                                                   ">
                                                    https://qnxmartb2b.com/
                                                </a>

                                                <br>

                                                <a href="https://qnxmartb2b.com/company_info"
                                                   style="
                                                       color:#15803d;
                                                       text-decoration:none;
                                                   ">
                                                    https://qnxmartb2b.com/company_info
                                                </a>
                                            </p>

                                        </td>
                                    </tr>

                                </table>

                                <p>
                                    चला, एकत्रितपणे आपल्या व्यवसायाची
                                    डिजिटल वाढ साध्य करूया!
                                </p>

                                <p style="margin-bottom:0;">
                                    सस्नेह,<br>
                                    <strong>QNX Mart Team</strong>
                                </p>

                            </td>
                        </tr>

                        <!-- FOOTER -->
                        <tr>
                            <td align="center"
                                style="
                                    background:#f8fafc;
                                    border-top:1px solid #e2e8f0;
                                    padding:20px;
                                    color:#64748b;
                                    font-size:12px;
                                    line-height:1.8;
                                ">

                                <p style="margin:0;">
                                    QNX Mart B2B
                                </p>

                                <p style="margin:5px 0;">
                                    <a href="https://qnxmartb2b.com/"
                                       style="
                                           color:#3525cd;
                                           text-decoration:none;
                                       ">
                                        qnxmartb2b.com
                                    </a>
                                </p>

                                <p style="margin:8px 0 0;">
                                    हा ईमेल व्यावसायिक संपर्कासाठी पाठवण्यात
                                    आला आहे.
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

        # -----------------------------------------
        # 5. PLAIN TEXT EMAIL
        # -----------------------------------------
        plain_message = """
नमस्कार व्यावसायिक मित्रांनो,

QNX Mart सोबत सहभागी होऊन आपल्या व्यवसायाची ऑनलाइन
उपस्थिती निर्माण करा आणि नवीन ग्राहकांपर्यंत पोहोचण्याची
संधी मिळवा.

QNX Mart वेबसाइट:
https://qnxmartb2b.com/

QNX Mart विषयी अधिक माहिती:
https://qnxmartb2b.com/company_info

सस्नेह,
QNX Mart Team
        """

        # -----------------------------------------
        # 6. GET BUSINESSMEN
        # -----------------------------------------
        businessmen_query = (
            Businessman.objects
            .filter(email__isnull=False)
            .exclude(email__exact="")
            .order_by("id")
        )

        # If resend=False, select only unsent emails
        if not resend:
            businessmen_query = businessmen_query.filter(
                email_sent=False
            )

        businessmen = list(businessmen_query[:limit])

        total_selected = len(businessmen)

        if total_selected == 0:
            return Response(
                {
                    "success": False,
                    "message": (
                        "No eligible businessmen found for email sending."
                    ),
                    "resend": resend,
                    "total_selected": 0,
                    "success_count": 0,
                    "failed_count": 0,
                    "errors": []
                },
                status=status.HTTP_404_NOT_FOUND
            )

        # -----------------------------------------
        # 7. SEND EMAILS
        # -----------------------------------------
        success_count = 0
        failed_count = 0
        errors = []

        for businessman in businessmen:

            email = (businessman.email or "").strip()

            if not email:
                failed_count += 1
                errors.append(
                    {
                        "businessman_id": businessman.id,
                        "error": "Email address is empty."
                    }
                )
                continue

            try:
                mail = EmailMultiAlternatives(
                    subject=subject,
                    body=plain_message,
                    from_email=settings.DEFAULT_FROM_EMAIL,
                    to=[email]
                )

                mail.attach_alternative(
                    html_message,
                    "text/html"
                )

                mail.send(fail_silently=False)

                # Update only after successful send
                businessman.email_sent = True
                businessman.email_sent_at = timezone.now()

                businessman.save(
                    update_fields=[
                        "email_sent",
                        "email_sent_at",
                        "updated_at"
                    ]
                )

                success_count += 1

            except Exception as e:
                failed_count += 1

                if len(errors) < 50:
                    errors.append(
                        {
                            "businessman_id": businessman.id,
                            "email": email,
                            "error": str(e)
                        }
                    )

        # -----------------------------------------
        # 8. FINAL RESPONSE
        # -----------------------------------------
        return Response(
            {
                "success": failed_count == 0,
                "message": "Email sending completed.",
                "resend": resend,
                "total_selected": total_selected,
                "success_count": success_count,
                "failed_count": failed_count,
                "errors": errors
            },
            status=status.HTTP_200_OK
        )
