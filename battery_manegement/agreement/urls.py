from django.urls import path
from .views import (
    # Company
    CompanyAgreementCreateAPIView,
    CompanyAgreementListAPIView,
    CompanySignAgreementAPIView,
    CompanyAgreementStatusAPIView,
    MyCompanyApprovedAgreementAPIView,
    MyCompanyAgreementListAPIView,
    CompanyAgreementDownloadAPIView,
    CompanyAgreementTerminateAPIView,
    # Marketing Partner
    MarketingPartnerAgreementCreateAPIView,
    MarketingPartnerAgreementListAPIView,
    MarketingPartnerSignAgreementAPIView,
    MarketingPartnerAgreementStatusAPIView,
    MyMarketingPartnerAgreementListAPIView,
    MyMarketingPartnerAgreementListAllAPIView,
    MarketingPartnerAgreementDownloadAPIView,
    MarketingPartnerAgreementTerminateAPIView,
    # Shared
    SampleAgreementDownloadAPIView,
)

urlpatterns = [
    # COMPANY AGREEMENT — ADMIN
    path('company-agreement/create/', CompanyAgreementCreateAPIView.as_view(), name='company-agreement-create'),                                        # admin: create draft
    path('company-agreement/list/', CompanyAgreementListAPIView.as_view(), name='company-agreement-list'),                                             # admin: list all
    path('company-agreement/approve/reject/', CompanyAgreementStatusAPIView.as_view(), name='company-agreement-approve'),                              # admin: approve / reject
    path('company-agreement/terminate/', CompanyAgreementTerminateAPIView.as_view(), name='company-agreement-terminate'),                              # admin: terminate

    # COMPANY AGREEMENT — COMPANY
    path('company-agreement/company-sign/', CompanySignAgreementAPIView.as_view(), name='company-agreement-company-sign'),                             # company: sign / reject
    path('company-agreement/my-list/', MyCompanyAgreementListAPIView.as_view(), name='my-company-agreement-list'),                                     # company: all own (any stage)
    path('company-agreement/my-approved/', MyCompanyApprovedAgreementAPIView.as_view(), name='my-company-approved-agreement'),                         # company: only approved
    path('company-agreement/download/', CompanyAgreementDownloadAPIView.as_view(), name='company-agreement-download'),                                 # company/admin: PDF
    
    # MARKETING PARTNER AGREEMENT — ADMIN
    path('marketing-partner-agreement/create/', MarketingPartnerAgreementCreateAPIView.as_view(), name='marketing-partner-agreement-create'),          # admin: create draft
    path('marketing-partner-agreement/list/', MarketingPartnerAgreementListAPIView.as_view(), name='marketing-partner-agreement-list'),                 # admin: list all
    path('marketing-partner-agreement/approve/reject/', MarketingPartnerAgreementStatusAPIView.as_view(), name='marketing-partner-agreement-approve'),   # admin: approve / reject
    path('marketing-partner-agreement/terminate/', MarketingPartnerAgreementTerminateAPIView.as_view(), name='marketing-partner-agreement-terminate'),   # admin: terminate

    # MARKETING PARTNER AGREEMENT — PARTNER
    path('marketing-partner-agreement/partner-sign/', MarketingPartnerSignAgreementAPIView.as_view(), name='marketing-partner-agreement-partner-sign'),  # partner: sign / reject
    path('marketing-partner-agreement/my-list/', MyMarketingPartnerAgreementListAllAPIView.as_view(), name='my-marketing-partner-agreement-list'),      # partner: all own (any stage)
    path('marketing-partner-agreement/my/', MyMarketingPartnerAgreementListAPIView.as_view(), name='my-marketing-partner-agreement'),                  # partner: only approved
    path('marketing-partner-agreement/download/', MarketingPartnerAgreementDownloadAPIView.as_view(), name='marketing-partner-agreement-download'),      # partner/admin: PDF

    # SHARED — PUBLIC
    path('agreement/sample/download/', SampleAgreementDownloadAPIView.as_view(), name='agreement-sample-download'),                                     # public: sample PDF
]