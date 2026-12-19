# from django.core.serializers import python
# from rest_framework import serializers

# from real_estate.utils import check_property_subscription
# from .models import (Property,PropertyImage,PropertyVideo,PropertyDocument,Amenity,PropertyEnquiry)
# from .models import Builder
# import json


# class AmenityCreateSerializer(serializers.ModelSerializer):
#     class Meta:
#         model = Amenity
#         fields = "__all__"

#     def validate_name(self, value):
#         if Amenity.objects.filter(name__iexact=value).exists():
#             raise serializers.ValidationError("Amenity name already exists.")
#         return value

#     def validate_slug(self, value):
#         if Amenity.objects.filter(slug=value).exists():
#             raise serializers.ValidationError("Slug already exists.")
#         return value


# from rest_framework import serializers
# from .models import Builder


# class BuilderSerializer(serializers.ModelSerializer):

#     class Meta:
#         model = Builder
#         fields = "__all__"
#         read_only_fields = [
#             "id",
#             "created_at",
#             "updated_at"
#         ]

#     def validate_website(self, value):

#         if not value:
#             return value

#         value = value.strip()

#         # www.example.com असेल तर https:// add करा
#         if value.startswith("www."):
#             value = "https://" + value

#         # example.com पण accept करायचे असल्यास
#         elif not value.startswith(("http://", "https://")):
#             value = "https://" + value

#         return value
    
# class PropertyImageSerializer(serializers.ModelSerializer):

#     class Meta:
#         model = PropertyImage
#         fields = [
#             "id",
#             "image_s3_key",
#             "caption",
#             "is_primary"
#         ]



# class PropertyVideoSerializer(serializers.ModelSerializer):

#     class Meta:
#         model = PropertyVideo
#         fields = [
#             "id",
#             "video_s3_key",
#             "title",
#             "is_featured"
#         ]



# class PropertyDocumentSerializer(serializers.ModelSerializer):

#     class Meta:
#         model = PropertyDocument
#         fields = [
#             "id",
#             "document_type",
#             "title",
#             "description"
#         ]




        
# class FlatTypeCreateSerializer(serializers.ModelSerializer):

#     class Meta:
#         model = FlatType
#         fields = [
#             "flat_type",
#             "area_sqft",
#             "carpet_area",
#             "built_up_area",
#             "balcony_area",
#             "bedrooms",
#             "bathrooms",
#             "balconies",
#             "kitchens",
#             "parking_count",
#             "description",
#             "is_available",
#         ]


# class FloorInfoCreateSerializer(serializers.ModelSerializer):

#     class Meta:
#         model = FloorInfo
#         fields = [
#             "floor_number",
#             "floor_name",
#             "total_units",
#             "available_units",
#             "expected_completion_date",
#         ]



# class PricingSlabCreateSerializer(serializers.ModelSerializer):

#     # Flat नसलेल्या property साठी हे fields blank/null राहू शकतात.
#     flat_type = serializers.CharField(
#         required=False,
#         allow_blank=True,
#         allow_null=True
#     )

#     floor = serializers.IntegerField(
#         required=False,
#         allow_null=True
#     )

#     class Meta:
#         model = PricingSlab
#         fields = [
#             "id",
#             "floor",
#             "flat_type",
#             "base_price",
#             "price_per_sqft",
#             "booking_amount",
#             "discount_percentage",
#             "gst_percentage",
#             "payment_schedule",
#             "additional_charges",
#             "is_available",
#         ]
#         read_only_fields = ["id"]

#     def validate(self, attrs):

#         floor = attrs.get("floor")
#         flat_type = attrs.get("flat_type")

#         # Flat pricing slab मध्ये दोन्ही values असणे आवश्यक आहे.
#         if floor is not None and not flat_type:
#             raise serializers.ValidationError({
#                 "flat_type": "flat_type is required when floor is provided."
#             })

#         if flat_type and floor is None:
#             raise serializers.ValidationError({
#                 "floor": "floor is required when flat_type is provided."
#             })

#         return attrs




# from django.db import transaction
# from rest_framework import serializers

# from .models import (
#     Property,
#     Amenity,
#     FlatType,
#     FloorInfo,
#     PricingSlab,
# )


# # ==========================================================
# # FLOOR-WISE PRICING PROPERTY TYPES
# # ==========================================================

# FLOOR_PRICING_PROPERTY_TYPES = {
#     Property.PropertyType.FLAT,
#     Property.PropertyType.COMMERCIAL,
#     Property.PropertyType.SHOP,
#     Property.PropertyType.OFFICE,
# }


# # ==========================================================
# # PROPERTY CREATE SERIALIZER
# # ==========================================================

# class PropertyCreateSerializer(serializers.ModelSerializer):

#     amenities = serializers.PrimaryKeyRelatedField(
#         many=True,
#         queryset=Amenity.objects.all(),
#         required=False
#     )

#     flat_types = FlatTypeCreateSerializer(
#         many=True,
#         required=False
#     )

#     floors = FloorInfoCreateSerializer(
#         many=True,
#         required=False
#     )

#     pricing_slabs = PricingSlabCreateSerializer(
#         many=True,
#         required=False
#     )

#     class Meta:
#         model = Property
#         fields = "__all__"

#         read_only_fields = [
#             "slug",
#             "agent",
#             "marketing_partner",
#             "source",
#             "created_at",
#             "updated_at",
#             "published_at",
#             "expiry_date",
#             "free_days",
#             "free_expiry_date",
#             "subscription_expiry_date",
#             "subscription_required",
#             "subscription_active",
#             "views_count",
#             "enquiry_count",
#             "favorite_count",
#             "status",
#             "status_approved",
#             "is_featured",
#             "is_verified",
#         ]

#     # ======================================================
#     # VALIDATION
#     # ======================================================

#     def validate(self, attrs):

#         property_type = attrs.get(
#             "property_type",
#             Property.PropertyType.FLAT
#         )

#         flat_types_data = attrs.get("flat_types", [])
#         floors_data = attrs.get("floors", [])
#         pricing_slabs_data = attrs.get("pricing_slabs", [])

#         # ==================================================
#         # VILLA / PLOT / WAREHOUSE / OTHER
#         # Direct base_price
#         # ==================================================

#         if property_type not in FLOOR_PRICING_PROPERTY_TYPES:

#             # If frontend sends price in slab, use first price.
#             if (
#                 attrs.get("base_price") is None
#                 and pricing_slabs_data
#             ):

#                 first_slab = pricing_slabs_data[0]

#                 slab_price = first_slab.get("base_price")

#                 if slab_price is not None:
#                     attrs["base_price"] = slab_price

#             if attrs.get("base_price") is None:
#                 raise serializers.ValidationError({
#                     "base_price": (
#                         "Base price is required for "
#                         "this property type."
#                     )
#                 })

#             # These property types do not use floor pricing.
#             attrs["flat_types"] = []
#             attrs["floors"] = []
#             attrs["pricing_slabs"] = []

#             return attrs

#         # ==================================================
#         # FLAT / COMMERCIAL / SHOP / OFFICE
#         # Mandatory nested data
#         # ==================================================

#         if not flat_types_data:
#             raise serializers.ValidationError({
#                 "flat_types": (
#                     "At least one unit type is required."
#                 )
#             })

#         if not floors_data:
#             raise serializers.ValidationError({
#                 "floors": (
#                     "At least one floor is required."
#                 )
#             })

#         if not pricing_slabs_data:
#             raise serializers.ValidationError({
#                 "pricing_slabs": (
#                     "At least one pricing slab is required."
#                 )
#             })

#         # ==================================================
#         # VALIDATE UNIT TYPES
#         # ==================================================

#         flat_type_names = []

#         for flat_type_data in flat_types_data:

#             unit_name = str(
#                 flat_type_data.get("flat_type", "")
#             ).strip()

#             if not unit_name:
#                 raise serializers.ValidationError({
#                     "flat_types": (
#                         "Unit type name is required."
#                     )
#                 })

#             flat_type_names.append(unit_name.lower())

#         if len(flat_type_names) != len(set(flat_type_names)):
#             raise serializers.ValidationError({
#                 "flat_types": (
#                     "Duplicate unit types are not allowed."
#                 )
#             })

#         # ==================================================
#         # VALIDATE FLOORS
#         # ==================================================

#         floor_numbers = []

#         total_floors = attrs.get("total_floors", 1)

#         for floor_data in floors_data:

#             floor_number = floor_data.get("floor_number")

#             if floor_number is None:
#                 raise serializers.ValidationError({
#                     "floors": (
#                         "floor_number is required."
#                     )
#                 })

#             if floor_number < 0:
#                 raise serializers.ValidationError({
#                     "floors": (
#                         "Floor number cannot be negative."
#                     )
#                 })

#             if floor_number > total_floors:
#                 raise serializers.ValidationError({
#                     "floors": (
#                         f"Floor {floor_number} exceeds "
#                         f"total_floors {total_floors}."
#                     )
#                 })

#             floor_numbers.append(floor_number)

#         if len(floor_numbers) != len(set(floor_numbers)):
#             raise serializers.ValidationError({
#                 "floors": (
#                     "Duplicate floor numbers are not allowed."
#                 )
#             })

#         # ==================================================
#         # VALIDATE PRICING SLABS
#         # ==================================================

#         pricing_pairs = set()

#         for pricing_data in pricing_slabs_data:

#             floor_number = pricing_data.get("floor")

#             unit_name = str(
#                 pricing_data.get("flat_type", "")
#             ).strip()

#             if floor_number is None:
#                 raise serializers.ValidationError({
#                     "pricing_slabs": (
#                         "Floor number is required "
#                         "for pricing."
#                     )
#                 })

#             if not unit_name:
#                 raise serializers.ValidationError({
#                     "pricing_slabs": (
#                         "Unit type is required for pricing."
#                     )
#                 })

#             # Floor must exist.
#             if floor_number not in floor_numbers:
#                 raise serializers.ValidationError({
#                     "pricing_slabs": (
#                         f"Floor {floor_number} "
#                         "does not exist in floors."
#                     )
#                 })

#             # Unit type must exist.
#             if unit_name.lower() not in flat_type_names:
#                 raise serializers.ValidationError({
#                     "pricing_slabs": (
#                         f"Unit type '{unit_name}' "
#                         "does not exist in flat_types."
#                     )
#                 })

#             pair = (
#                 floor_number,
#                 unit_name.lower()
#             )

#             if pair in pricing_pairs:
#                 raise serializers.ValidationError({
#                     "pricing_slabs": (
#                         "Duplicate floor and unit type "
#                         "pricing combination is not allowed."
#                     )
#                 })

#             pricing_pairs.add(pair)

#         # ==================================================
#         # EACH DECLARED UNIT TYPE NEEDS A PRICING SLAB
#         # ==================================================

#         priced_unit_types = {
#             unit_name
#             for _, unit_name in pricing_pairs
#         }

#         missing_unit_types = (
#             set(flat_type_names) - priced_unit_types
#         )

#         if missing_unit_types:
#             raise serializers.ValidationError({
#                 "pricing_slabs": (
#                     "Pricing slab missing for unit types: "
#                     + ", ".join(sorted(missing_unit_types))
#                 )
#             })

#         return attrs

#     # ======================================================
#     # CREATE PROPERTY WITH NESTED DATA
#     # ======================================================

#     @transaction.atomic
#     def create(self, validated_data):

#         amenities = validated_data.pop(
#             "amenities",
#             []
#         )

#         flat_types_data = validated_data.pop(
#             "flat_types",
#             []
#         )

#         floors_data = validated_data.pop(
#             "floors",
#             []
#         )

#         pricing_slabs_data = validated_data.pop(
#             "pricing_slabs",
#             []
#         )

#         # ==================================================
#         # CREATE MAIN PROPERTY
#         # ==================================================

#         property_obj = Property.objects.create(
#             **validated_data
#         )

#         # ==================================================
#         # SAVE AMENITIES
#         # ==================================================

#         if amenities:
#             property_obj.amenities.set(amenities)

#         # ==================================================
#         # NON-FLOOR PROPERTIES
#         # ==================================================

#         if (
#             property_obj.property_type
#             not in FLOOR_PRICING_PROPERTY_TYPES
#         ):
#             return property_obj

#         # ==================================================
#         # CREATE UNIT TYPES
#         # ==================================================

#         flat_type_map = {}

#         for flat_type_data in flat_types_data:

#             flat_type_obj = FlatType.objects.create(
#                 property=property_obj,
#                 **flat_type_data
#             )

#             unit_key = (
#                 flat_type_obj.flat_type.strip().lower()
#             )

#             flat_type_map[unit_key] = flat_type_obj

#         # ==================================================
#         # CREATE FLOORS
#         # ==================================================

#         floor_map = {}

#         for floor_data in floors_data:

#             floor_obj = FloorInfo.objects.create(
#                 property=property_obj,
#                 **floor_data
#             )

#             floor_map[
#                 floor_obj.floor_number
#             ] = floor_obj

#         # ==================================================
#         # CREATE FLOOR-WISE PRICING SLABS
#         # ==================================================

#         for pricing_data in pricing_slabs_data:

#             slab_data = pricing_data.copy()

#             floor_number = slab_data.pop("floor")

#             flat_type_name = slab_data.pop(
#                 "flat_type"
#             )

#             unit_key = (
#                 flat_type_name.strip().lower()
#             )

#             PricingSlab.objects.create(
#                 property=property_obj,
#                 floor=floor_map[floor_number],
#                 flat_type=flat_type_map[unit_key],
#                 **slab_data
#             )

#         return property_obj

# class PropertyEnquiryCreateSerializer(serializers.ModelSerializer):

#     property_details = PropertyDetailSerializer(
#         source="property",
#         read_only=True
#     )

#     class Meta:
#         model = PropertyEnquiry
#         fields = [
#             "id",
#             "property",
#             "customer_name",
#             "customer_email",
#             "customer_mobile",
#             "message",
#             "status",
#             "flat_type",
#             "budget_min",
#             "budget_max",
#             "assigned_channel_partner",
#             "assigned_at",
#             "followup_date",
#             "created_at",
#             "updated_at",
#             "property_details",   # comma added
#         ]

#         read_only_fields = [
#             "id",
#             "status",
#             "assigned_channel_partner",
#             "assigned_at",
#             "created_at",
#             "updated_at",
#             "property_details",
#         ]

#     def validate_customer_mobile(self, value):

#         if not value.isdigit():
#             raise serializers.ValidationError(
#                 "Enter a valid mobile number."
#             )

#         if len(value) != 10:
#             raise serializers.ValidationError(
#                 "Mobile number must be 10 digits."
#             )

#         return value

               
    
# class PropertyEnquiryFilterSerializer(serializers.Serializer):
#     property = serializers.IntegerField(required=False)
#     assigned_agent = serializers.IntegerField(required=False)
#     customer_name = serializers.CharField(required=False)
#     status = serializers.CharField(required=False)
#     search = serializers.CharField(required=False)    
    
    
# from rest_framework import serializers
# from .models import RealEstateChannelPartner


# class RealEstateChannelPartnerSerializer(serializers.ModelSerializer):

#     class Meta:
#         model = RealEstateChannelPartner
#         fields = [
#             'id',
#             'user',
#             'name',
#             'company_name',
#             'mobile',
#             'email',
#             'address',
#             'city',
#             'state',
#             'pincode',
#             'cp_code',
#             'rera_number',
#             'commission_percentage',
#             'status',
#             'notes',
#             'created_at',
#             'updated_at',
#         ]

#         read_only_fields = [
#             'id',
#             'created_at',
#             'updated_at',
#         ]

#     def validate_cp_code(self, value):
#         value = value.strip().upper()

#         if RealEstateChannelPartner.objects.filter(
#             cp_code=value
#         ).exists():
#             raise serializers.ValidationError(
#                 "CP Code already exists."
#             )

#         return value

#     def validate_mobile(self, value):
#         value = value.strip()

#         if RealEstateChannelPartner.objects.filter(
#             mobile=value
#         ).exists():
#             raise serializers.ValidationError(
#                 "Mobile number already exists."
#             )

#         return value    
    
    
    
# from rest_framework import serializers
# from .models import RealEstatePropertyCommission


# class RealEstatePropertyCommissionSerializer(
#     serializers.ModelSerializer
# ):

#     class Meta:
#         model = RealEstatePropertyCommission

#         fields = [
#             'id',
#             'property',
#             'channel_partner',
#             'sale_price',
#             'cp_commission_percentage',
#             'cp_commission_amount',
#             'business_partner_percentage',
#             'business_partner_amount',
#             'cp_final_amount',
#             'created_at',
#             'updated_at',
#         ]

#         read_only_fields = [
#             'id',
#             'cp_commission_percentage',
#             'cp_commission_amount',
#             'business_partner_amount',
#             'cp_final_amount',
#             'created_at',
#             'updated_at',
#         ]    
        
# class PricingSlabListSerializer(serializers.ModelSerializer):

#     floor = serializers.IntegerField(
#         source="floor.floor_number"
#     )

#     flat_type = serializers.CharField(
#         source="flat_type.flat_type"
#     )

#     class Meta:
#         model = PricingSlab
#         fields = [
#             "id",
#             "floor",
#             "flat_type",
#             "base_price",
#             "price_per_sqft",
#             "booking_amount",
#             "discount_percentage",
#             "gst_percentage",
#             "payment_schedule",
#             "additional_charges",
#             "is_available",
#         ]        
        


# class ApprovedPropertyListSerializer(serializers.ModelSerializer):

#     amenities = AmenityCreateSerializer(
#         many=True,
#         read_only=True
#     )

#     flat_types = FlatTypeCreateSerializer(
#         many=True,
#         read_only=True
#     )

#     floors = FloorInfoCreateSerializer(
#         many=True,
#         read_only=True
#     )

#     pricing_slabs = PricingSlabListSerializer(
#         many=True,
#         read_only=True
#     )

#     builder = BuilderSerializer(
#         read_only=True
#     )

#     images = PropertyImageSerializer(
#         many=True,
#     )

#     videos = PropertyVideoSerializer(
#         many=True,
#         read_only=True
#     )
    
#     agent_user_id = serializers.IntegerField(
#         source="agent_id",
#         read_only=True,
#         allow_null=True
#     )

#     # Subscription
#     subscription_required = serializers.SerializerMethodField()

#     class Meta:
#         model = Property
#         fields = [
#             "id",
#             "title",
#             "slug",
#             "agent_user_id",
#             "description",
#             "property_type",
#             "transaction_type",
#             "status",
#             "status_approved",

#             "city",
#             "area",
#             "address",
#             "landmark",
#             "pincode",
#             "latitude",
#             "longitude",
#             "google_location_url",
#             "ready_to_move",
#             "is_under_construction",
#             "total_area",
#             "plot_area",
#             "total_floors",
#             "total_towers",
#             "base_price",

#             # Builder
#             "builder",

#             # Amenities
#             "amenities",

#             # Images / Videos
#             "images",
#             "videos",

#             "rera_number",
#             "rera_qr_code",
#             "rera_website",
#             "rera_additional_urls",

#             "property_website_url",
#             "is_under_construction",
#             "possession_date",
#             "completion_percentage",
#             "features",

#             "is_featured",
#             "is_verified",
#             "is_negotiable",

#             "referral_code",

#             "flat_types",
#             "floors",
#             "pricing_slabs",

#             "created_at",
#             "updated_at",
#             "published_at",
#             "expiry_date",

#             # Subscription
#             "source",
#             "free_days",
#             "free_expiry_date",
#             "subscription_required",
#             "subscription_active",
#         ]

#     def get_subscription_required(self, obj):

#         return check_property_subscription(obj)
    
    
    
    
    

# class PropertyUpdateSerializer(serializers.ModelSerializer):

#     amenities = serializers.PrimaryKeyRelatedField(many=True,queryset=Amenity.objects.all(),required=False)
#     flat_types = FlatTypeCreateSerializer(many=True,required=False)
#     floors = FloorInfoCreateSerializer(many=True,required=False)
#     pricing_slabs = PricingSlabCreateSerializer(many=True,required=False)
#     google_location_url = serializers.CharField(required=False,allow_blank=True,allow_null=True)
#     rera_website = serializers.CharField(required=False,allow_blank=True,allow_null=True)
#     property_website_url = serializers.CharField(required=False,allow_blank=True,allow_null=True)

#     class Meta:
#         model = Property

#         fields = [
#             "title",
#             "description",
#             "property_type",
#             "transaction_type",
#             "property_condition",
#             "status",
#             "city",
#             "area",
#             "address",
#             "landmark",
#             "pincode",
#             "latitude",
#             "longitude",
#             "google_location_url",
#             "total_area",
#             "plot_area",
#             "total_floors",
#             "total_towers",
#             "builder",
#             "amenities",
#             "rera_number",
#             "rera_qr_code",
#             "rera_website",
#             "rera_additional_urls",
#             "property_website_url",
#             "is_under_construction",
#             "ready_to_move",
#             "possession_date",
#             "completion_percentage",
#             "features",
#             "is_featured",
#             "is_verified",
#             "is_negotiable",
#             "referral_code",
#             "flat_types",
#             "floors",
#             "pricing_slabs",
#         ]

#     def update(self, instance, validated_data):

#         amenities = validated_data.pop("amenities", None)
#         flat_types = validated_data.pop("flat_types", None)
#         floors = validated_data.pop("floors", None)
#         pricing_slabs = validated_data.pop("pricing_slabs", None)

#         # =======================================
#         # UPDATE PROPERTY FIELDS
#         # =======================================

#         for attr, value in validated_data.items():
#             setattr(instance, attr, value)

#         instance.save()

#         # =======================================
#         # UPDATE AMENITIES
#         # =======================================

#         if amenities is not None:
#             instance.amenities.set(amenities)

#         # =======================================
#         # UPDATE EXISTING / CREATE FLAT TYPES
#         # =======================================

#         if flat_types is not None:

#             for flat_type_data in flat_types:

#                 flat_type_id = flat_type_data.pop("id", None)

#                 if flat_type_id:

#                     try:
#                         flat_obj = FlatType.objects.get(
#                             id=flat_type_id,
#                             property=instance
#                         )

#                     except FlatType.DoesNotExist:
#                         raise serializers.ValidationError({
#                             "flat_types": (
#                                 f"FlatType ID {flat_type_id} "
#                                 "does not belong to this property."
#                             )
#                         })

#                     # Update existing record
#                     for attr, value in flat_type_data.items():
#                         setattr(flat_obj, attr, value)

#                     flat_obj.save()

#                 else:

#                     # Create new record if ID is not supplied
#                     FlatType.objects.create(
#                         property=instance,
#                         **flat_type_data
#                     )

#         # =======================================
#         # UPDATE EXISTING / CREATE FLOORS
#         # =======================================

#         if floors is not None:

#             for floor_data in floors:

#                 floor_id = floor_data.pop("id", None)

#                 if floor_id:

#                     try:
#                         floor_obj = FloorInfo.objects.get(
#                             id=floor_id,
#                             property=instance
#                         )

#                     except FloorInfo.DoesNotExist:
#                         raise serializers.ValidationError({
#                             "floors": (
#                                 f"Floor ID {floor_id} "
#                                 "does not belong to this property."
#                             )
#                         })

#                     for attr, value in floor_data.items():
#                         setattr(floor_obj, attr, value)

#                     floor_obj.save()

#                 else:

#                     FloorInfo.objects.create(
#                         property=instance,
#                         **floor_data
#                     )

#         # =======================================
#         # UPDATE EXISTING / CREATE PRICING SLABS
#         # =======================================

#         if pricing_slabs is not None:

#             for pricing_data in pricing_slabs:

#                 pricing_id = pricing_data.pop("id", None)

#                 if pricing_id:

#                     try:
#                         pricing_obj = PricingSlab.objects.get(
#                             id=pricing_id,
#                             property=instance
#                         )

#                     except PricingSlab.DoesNotExist:
#                         raise serializers.ValidationError({
#                             "pricing_slabs": (
#                                 f"PricingSlab ID {pricing_id} "
#                                 "does not belong to this property."
#                             )
#                         })

#                     for attr, value in pricing_data.items():
#                         setattr(pricing_obj, attr, value)

#                     pricing_obj.save()

#                 else:

#                     PricingSlab.objects.create(
#                         property=instance,
#                         **pricing_data
#                     )

#         return instance


from django.db import transaction
from rest_framework import serializers

from real_estate.utils import check_property_subscription
from .models import (
    Property, PropertyImage, PropertyVideo, PropertyDocument,
    Amenity, PropertyEnquiry, Builder, FlatType, FloorInfo,
    PricingSlab, RealEstateChannelPartner,
    RealEstatePropertyCommission,
)




class AmenityCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Amenity
        fields = "__all__"

    def validate_name(self, value):
        if Amenity.objects.filter(name__iexact=value).exists():
            raise serializers.ValidationError("Amenity name already exists.")
        return value

    def validate_slug(self, value):
        if Amenity.objects.filter(slug=value).exists():
            raise serializers.ValidationError("Slug already exists.")
        return value




class BuilderSerializer(serializers.ModelSerializer):

    class Meta:
        model = Builder
        fields = "__all__"
        read_only_fields = [
            "id",
            "created_at",
            "updated_at"
        ]

    def validate_website(self, value):

        if not value:
            return value

        value = value.strip()

        # www.example.com असेल तर https:// add करा
        if value.startswith("www."):
            value = "https://" + value

        # example.com पण accept करायचे असल्यास
        elif not value.startswith(("http://", "https://")):
            value = "https://" + value

        return value
    
class PropertyImageSerializer(serializers.ModelSerializer):

    class Meta:
        model = PropertyImage
        fields = [
            "id",
            "image_s3_key",
            "caption",
            "is_primary"
        ]



class PropertyVideoSerializer(serializers.ModelSerializer):

    class Meta:
        model = PropertyVideo
        fields = [
            "id",
            "video_s3_key",
            "title",
            "is_featured"
        ]



class PropertyDocumentSerializer(serializers.ModelSerializer):

    class Meta:
        model = PropertyDocument
        fields = [
            "id",
            "document_type",
            "title",
            "description"
        ]




        
class FlatTypeCreateSerializer(serializers.ModelSerializer):

    class Meta:
        model = FlatType
        fields = [
            "flat_type",
            "area_sqft",
            "carpet_area",
            "built_up_area",
            "balcony_area",
            "bedrooms",
            "bathrooms",
            "balconies",
            "kitchens",
            "parking_count",
            "description",
            "is_available",
        ]


class FloorInfoCreateSerializer(serializers.ModelSerializer):

    class Meta:
        model = FloorInfo
        fields = [
            "floor_number",
            "floor_name",
            "total_units",
            "available_units",
            "expected_completion_date",
        ]



class PricingSlabCreateSerializer(serializers.ModelSerializer):

    # Floor is mandatory for floor-wise pricing
    floor = serializers.IntegerField(
        required=True
    )

    # Flat: required (checked by parent serializer)
    # Commercial / Shop / Office: NULL allowed
    flat_type = serializers.CharField(
        required=False,
        allow_blank=True,
        allow_null=True,
        trim_whitespace=True
    )

    class Meta:
        model = PricingSlab

        fields = [
            "id",
            "floor",
            "flat_type",
            "base_price",
            "price_per_sqft",
            "booking_amount",
            "discount_percentage",
            "gst_percentage",
            "payment_schedule",
            "additional_charges",
            "is_available",
        ]

        read_only_fields = ["id"]

    def validate(self, attrs):

        floor = attrs.get("floor")

        if floor is None:
            raise serializers.ValidationError({
                "floor": "Floor number is required."
            })

        # Normalize blank unit type to None
        flat_type = attrs.get("flat_type")

        if flat_type is None or not str(flat_type).strip():
            attrs["flat_type"] = None
        else:
            attrs["flat_type"] = flat_type.strip()

        # Property-specific validation happens in
        # PropertyCreateSerializer.validate()

        return attrs

class FlatTypeDetailSerializer(FlatTypeCreateSerializer):
    id = serializers.IntegerField(read_only=True)

    class Meta(FlatTypeCreateSerializer.Meta):
        fields = ["id"] + FlatTypeCreateSerializer.Meta.fields


class FloorInfoDetailSerializer(FloorInfoCreateSerializer):
    id = serializers.IntegerField(read_only=True)

    class Meta(FloorInfoCreateSerializer.Meta):
        fields = ["id"] + FloorInfoCreateSerializer.Meta.fields


class PricingSlabDetailSerializer(serializers.ModelSerializer):
    # Match the input shape: floor number and unit name, not FK IDs.
    floor = serializers.IntegerField(source="floor.floor_number", read_only=True, allow_null=True)
    flat_type = serializers.CharField(source="flat_type.flat_type", read_only=True, allow_null=True)

    class Meta:
        model = PricingSlab
        fields = [
            "id", "floor", "flat_type", "base_price", "price_per_sqft",
            "booking_amount", "discount_percentage", "gst_percentage",
            "payment_schedule", "additional_charges", "is_available",
        ]


class PropertyDetailSerializer(serializers.ModelSerializer):

    amenities = serializers.PrimaryKeyRelatedField(
        many=True,
        queryset=Amenity.objects.all(),
        required=False,
        write_only=True
    )

    amenity_details = AmenityCreateSerializer(
        many=True,
        read_only=True,
        source="amenities"
    )

    images = PropertyImageSerializer(
        many=True,
        read_only=True
    )

    videos = PropertyVideoSerializer(
        many=True,
        read_only=True
    )

    documents = PropertyDocumentSerializer(
        many=True,
        read_only=True
    )

    # ---------------------------------------
    # UNIT / FLAT TYPES
    # ---------------------------------------

    flat_types = FlatTypeDetailSerializer(
        many=True,
        read_only=True
    )

    # ---------------------------------------
    # FLOOR DETAILS
    # ---------------------------------------

    floors = FloorInfoDetailSerializer(
        many=True,
        read_only=True
    )

    # ---------------------------------------
    # FLOOR-WISE PRICING
    # ---------------------------------------

    pricing_slabs = PricingSlabDetailSerializer(
        many=True,
        read_only=True
    )

    free_days_remaining = serializers.IntegerField(
        read_only=True
    )

    subscription_days_remaining = serializers.IntegerField(
        read_only=True
    )

    class Meta:
        model = Property
        fields = "__all__"






from django.db import transaction
from rest_framework import serializers

from .models import (
    Property,
    Amenity,
    FlatType,
    FloorInfo,
    PricingSlab,
)


# ==========================================================
# PROPERTY TYPE CONFIGURATION
# ==========================================================

FLOOR_PRICING_PROPERTY_TYPES = {
    Property.PropertyType.FLAT,
    Property.PropertyType.COMMERCIAL,
    Property.PropertyType.SHOP,
    Property.PropertyType.OFFICE,
}

# Commercial / Shop / Office can have NULL flat_type.
OPTIONAL_UNIT_PROPERTY_TYPES = {
    Property.PropertyType.COMMERCIAL,
    Property.PropertyType.SHOP,
    Property.PropertyType.OFFICE,
}


# ==========================================================
# PROPERTY CREATE SERIALIZER
# ==========================================================

class PropertyCreateSerializer(serializers.ModelSerializer):

    amenities = serializers.PrimaryKeyRelatedField(
        many=True,
        queryset=Amenity.objects.all(),
        required=False
    )

    flat_types = FlatTypeCreateSerializer(
        many=True,
        required=False
    )

    floors = FloorInfoCreateSerializer(
        many=True,
        required=False
    )

    pricing_slabs = PricingSlabCreateSerializer(
        many=True,
        required=False
    )

    class Meta:
        model = Property
        fields = "__all__"

        read_only_fields = [
            "slug",
            "agent",
            "marketing_partner",
            "source",
            "created_at",
            "updated_at",
            "published_at",
            "expiry_date",
            "free_days",
            "free_expiry_date",
            "subscription_expiry_date",
            "subscription_required",
            "subscription_active",
            "views_count",
            "enquiry_count",
            "favorite_count",
            "status",
            "status_approved",
            "is_featured",
            "is_verified",
        ]

    # ======================================================
    # VALIDATION
    # ======================================================

    def validate(self, attrs):

        property_type = attrs.get(
            "property_type",
            Property.PropertyType.FLAT
        )

        flat_types_data = attrs.get("flat_types", [])
        floors_data = attrs.get("floors", [])
        pricing_slabs_data = attrs.get(
            "pricing_slabs",
            []
        )

        # ==================================================
        # VILLA / PLOT / WAREHOUSE / OTHER
        # DIRECT BASE PRICE
        # ==================================================

        if property_type not in FLOOR_PRICING_PROPERTY_TYPES:

            # Support the existing fallback where the
            # frontend supplies a price inside a slab.
            if (
                attrs.get("base_price") is None
                and pricing_slabs_data
            ):

                first_slab = pricing_slabs_data[0]

                slab_price = first_slab.get(
                    "base_price"
                )

                if slab_price is not None:
                    attrs["base_price"] = slab_price

            if attrs.get("base_price") is None:

                raise serializers.ValidationError({
                    "base_price": (
                        "Base price is required for "
                        "this property type."
                    )
                })

            # Non-floor property types use direct pricing.
            attrs["flat_types"] = []
            attrs["floors"] = []
            attrs["pricing_slabs"] = []

            return attrs

        # ==================================================
        # FLAT / COMMERCIAL / SHOP / OFFICE
        # ==================================================

        # Flat must have at least one unit type.
        # Commercial / Shop / Office allow no unit types.
        if (
            property_type
            not in OPTIONAL_UNIT_PROPERTY_TYPES
        ):

            if not flat_types_data:

                raise serializers.ValidationError({
                    "flat_types": (
                        "At least one unit type is required."
                    )
                })

        # Floors are mandatory for all four types.
        if not floors_data:

            raise serializers.ValidationError({
                "floors": (
                    "At least one floor is required."
                )
            })

        # Pricing slabs are mandatory for all four types.
        if not pricing_slabs_data:

            raise serializers.ValidationError({
                "pricing_slabs": (
                    "At least one pricing slab is required."
                )
            })

        # ==================================================
        # VALIDATE UNIT TYPES
        # ==================================================

        flat_type_names = []

        for flat_type_data in flat_types_data:

            unit_name = str(
                flat_type_data.get("flat_type") or ""
            ).strip()

            if not unit_name:

                raise serializers.ValidationError({
                    "flat_types": (
                        "Unit type name is required "
                        "when a unit is provided."
                    )
                })

            flat_type_names.append(
                unit_name.lower()
            )

        if (
            len(flat_type_names)
            != len(set(flat_type_names))
        ):

            raise serializers.ValidationError({
                "flat_types": (
                    "Duplicate unit types are not allowed."
                )
            })

        # ==================================================
        # VALIDATE FLOORS
        # ==================================================

        floor_numbers = []

        total_floors = attrs.get(
            "total_floors",
            1
        )

        for floor_data in floors_data:

            floor_number = floor_data.get(
                "floor_number"
            )

            if floor_number is None:

                raise serializers.ValidationError({
                    "floors": (
                        "floor_number is required."
                    )
                })

            # Ground Floor = 0.
            if floor_number < 0:

                raise serializers.ValidationError({
                    "floors": (
                        "Floor number cannot be negative."
                    )
                })

            if floor_number > total_floors:

                raise serializers.ValidationError({
                    "floors": (
                        f"Floor {floor_number} exceeds "
                        f"total_floors {total_floors}."
                    )
                })

            floor_numbers.append(
                floor_number
            )

        if (
            len(floor_numbers)
            != len(set(floor_numbers))
        ):

            raise serializers.ValidationError({
                "floors": (
                    "Duplicate floor numbers are not allowed."
                )
            })

        # ==================================================
        # VALIDATE PRICING SLABS
        # ==================================================

        pricing_pairs = set()
        priced_unit_types = set()

        for index, pricing_data in enumerate(
            pricing_slabs_data
        ):

            floor_number = pricing_data.get(
                "floor"
            )

            raw_unit_name = pricing_data.get(
                "flat_type"
            )

            # Normalize null, empty string and whitespace.
            unit_name = str(
                raw_unit_name or ""
            ).strip()

            if not unit_name:
                unit_name = None

            # ----------------------------------------------
            # FLOOR REQUIRED
            # ----------------------------------------------

            if floor_number is None:

                raise serializers.ValidationError({
                    "pricing_slabs": (
                        f"Pricing slab {index + 1}: "
                        "Floor number is required."
                    )
                })

            # ----------------------------------------------
            # FLOOR MUST EXIST
            # ----------------------------------------------

            if floor_number not in floor_numbers:

                raise serializers.ValidationError({
                    "pricing_slabs": (
                        f"Pricing slab {index + 1}: "
                        f"Floor {floor_number} "
                        "does not exist in floors."
                    )
                })

            # ----------------------------------------------
            # UNIT TYPE VALIDATION
            # ----------------------------------------------

            if unit_name is None:

                # FLAT requires a unit type.
                if (
                    property_type
                    not in OPTIONAL_UNIT_PROPERTY_TYPES
                ):

                    raise serializers.ValidationError({
                        "pricing_slabs": (
                            f"Pricing slab {index + 1}: "
                            "flat_type is required "
                            "for Flat properties."
                        )
                    })

            else:

                normalized_unit = unit_name.lower()

                # If provided, unit must exist in flat_types.
                if normalized_unit not in flat_type_names:

                    raise serializers.ValidationError({
                        "pricing_slabs": (
                            f"Pricing slab {index + 1}: "
                            f"Unit type '{unit_name}' "
                            "does not exist in flat_types."
                        )
                    })

                priced_unit_types.add(
                    normalized_unit
                )

            # ----------------------------------------------
            # PREVENT DUPLICATE PRICING
            # ----------------------------------------------

            pricing_pair = (
                floor_number,
                unit_name.lower() if unit_name else None
            )

            if pricing_pair in pricing_pairs:

                raise serializers.ValidationError({
                    "pricing_slabs": (
                        f"Pricing slab {index + 1}: "
                        "Duplicate floor and unit type "
                        "pricing combination is not allowed."
                    )
                })

            pricing_pairs.add(
                pricing_pair
            )

            # Save normalized value in validated data.
            pricing_data["flat_type"] = unit_name

        # ==================================================
        # EVERY PROVIDED UNIT TYPE MUST HAVE PRICING
        # ==================================================

        missing_unit_types = (
            set(flat_type_names) - priced_unit_types
        )

        if missing_unit_types:

            raise serializers.ValidationError({
                "pricing_slabs": (
                    "Pricing slab missing for unit types: "
                    + ", ".join(
                        sorted(missing_unit_types)
                    )
                )
            })

        return attrs

    # ======================================================
    # CREATE PROPERTY AND NESTED DATA
    # ======================================================

    @transaction.atomic
    def create(self, validated_data):

        amenities = validated_data.pop(
            "amenities",
            []
        )

        flat_types_data = validated_data.pop(
            "flat_types",
            []
        )

        floors_data = validated_data.pop(
            "floors",
            []
        )

        pricing_slabs_data = validated_data.pop(
            "pricing_slabs",
            []
        )

        # ==================================================
        # CREATE PROPERTY
        # ==================================================

        property_obj = Property.objects.create(
            **validated_data
        )

        # ==================================================
        # SAVE AMENITIES
        # ==================================================

        if amenities:

            property_obj.amenities.set(
                amenities
            )

        # ==================================================
        # NON-FLOOR PROPERTIES
        # ==================================================

        if (
            property_obj.property_type
            not in FLOOR_PRICING_PROPERTY_TYPES
        ):

            return property_obj

        # ==================================================
        # CREATE FLAT / UNIT TYPES
        # ==================================================

        flat_type_map = {}

        for flat_type_data in flat_types_data:

            flat_type_obj = FlatType.objects.create(
                property=property_obj,
                **flat_type_data
            )

            unit_key = (
                flat_type_obj.flat_type
                .strip()
                .lower()
            )

            flat_type_map[
                unit_key
            ] = flat_type_obj

        # ==================================================
        # CREATE FLOOR RECORDS
        # ==================================================

        floor_map = {}

        for floor_data in floors_data:

            floor_obj = FloorInfo.objects.create(
                property=property_obj,
                **floor_data
            )

            floor_map[
                floor_obj.floor_number
            ] = floor_obj

        # ==================================================
        # CREATE FLOOR-WISE PRICING SLABS
        # ==================================================

        for pricing_data in pricing_slabs_data:

            slab_data = pricing_data.copy()

            floor_number = slab_data.pop(
                "floor"
            )

            flat_type_name = slab_data.pop(
                "flat_type",
                None
            )

            # Commercial / Shop / Office:
            # flat_type_obj may be None.
            flat_type_obj = None

            if flat_type_name:

                unit_key = (
                    flat_type_name.strip().lower()
                )

                flat_type_obj = flat_type_map[
                    unit_key
                ]

            PricingSlab.objects.create(
                property=property_obj,
                floor=floor_map[floor_number],
                flat_type=flat_type_obj,
                **slab_data
            )

        return property_obj


class PropertyEnquiryCreateSerializer(serializers.ModelSerializer):

    property_details = PropertyDetailSerializer(
        source="property",
        read_only=True
    )

    class Meta:
        model = PropertyEnquiry
        fields = [
            "id",
            "property",
            "customer_name",
            "customer_email",
            "customer_mobile",
            "message",
            "status",
            "flat_type",
            "budget_min",
            "budget_max",
            "assigned_channel_partner",
            "assigned_at",
            "followup_date",
            "created_at",
            "updated_at",
            "property_details",   # comma added
        ]

        read_only_fields = [
            "id",
            "status",
            "assigned_channel_partner",
            "assigned_at",
            "created_at",
            "updated_at",
            "property_details",
        ]

    def validate_customer_mobile(self, value):

        if not value.isdigit():
            raise serializers.ValidationError(
                "Enter a valid mobile number."
            )

        if len(value) != 10:
            raise serializers.ValidationError(
                "Mobile number must be 10 digits."
            )

        return value

               
    
class PropertyEnquiryFilterSerializer(serializers.Serializer):
    property = serializers.IntegerField(required=False)
    assigned_agent = serializers.IntegerField(required=False)
    customer_name = serializers.CharField(required=False)
    status = serializers.CharField(required=False)
    search = serializers.CharField(required=False)    
    
    


class RealEstateChannelPartnerSerializer(serializers.ModelSerializer):

    class Meta:
        model = RealEstateChannelPartner
        fields = [
            'id',
            'user',
            'name',
            'company_name',
            'mobile',
            'email',
            'address',
            'city',
            'state',
            'pincode',
            'cp_code',
            'rera_number',
            'commission_percentage',
            'status',
            'notes',
            'created_at',
            'updated_at',
        ]

        read_only_fields = [
            'id',
            'created_at',
            'updated_at',
        ]

    def validate_cp_code(self, value):
        value = value.strip().upper()

        if RealEstateChannelPartner.objects.filter(
            cp_code=value
        ).exists():
            raise serializers.ValidationError(
                "CP Code already exists."
            )

        return value

    def validate_mobile(self, value):
        value = value.strip()

        if RealEstateChannelPartner.objects.filter(
            mobile=value
        ).exists():
            raise serializers.ValidationError(
                "Mobile number already exists."
            )

        return value    
    
    
    


class RealEstatePropertyCommissionSerializer(
    serializers.ModelSerializer
):

    class Meta:
        model = RealEstatePropertyCommission

        fields = [
            'id',
            'property',
            'channel_partner',
            'sale_price',
            'cp_commission_percentage',
            'cp_commission_amount',
            'business_partner_percentage',
            'business_partner_amount',
            'cp_final_amount',
            'created_at',
            'updated_at',
        ]

        read_only_fields = [
            'id',
            'cp_commission_percentage',
            'cp_commission_amount',
            'business_partner_amount',
            'cp_final_amount',
            'created_at',
            'updated_at',
        ]    
        
class PricingSlabListSerializer(serializers.ModelSerializer):

    floor = serializers.SerializerMethodField()
    flat_type = serializers.SerializerMethodField()

    class Meta:
        model = PricingSlab

        fields = [
            "id",
            "floor",
            "flat_type",
            "base_price",
            "price_per_sqft",
            "booking_amount",
            "discount_percentage",
            "gst_percentage",
            "payment_schedule",
            "additional_charges",
            "is_available",
        ]

    def get_floor(self, obj):
        if obj.floor is None:
            return None

        return obj.floor.floor_number

    def get_flat_type(self, obj):
        if obj.flat_type is None:
            return None

        return obj.flat_type.flat_type       
        


class ApprovedPropertyListSerializer(serializers.ModelSerializer):

    amenities = AmenityCreateSerializer(
        many=True,
        read_only=True
    )

    flat_types = FlatTypeCreateSerializer(
        many=True,
        read_only=True
    )

    floors = FloorInfoCreateSerializer(
        many=True,
        read_only=True
    )

    pricing_slabs = PricingSlabListSerializer(
        many=True,
        read_only=True
    )

    builder = BuilderSerializer(
        read_only=True
    )

    images = PropertyImageSerializer(
        many=True,
    )

    videos = PropertyVideoSerializer(
        many=True,
        read_only=True
    )
    
    agent_user_id = serializers.IntegerField(
        source="agent_id",
        read_only=True,
        allow_null=True
    )

    # Subscription
    subscription_required = serializers.SerializerMethodField()

    class Meta:
        model = Property
        fields = [
            "id",
            "title",
            "slug",
            "agent_user_id",
            "description",
            "property_type",
            "transaction_type",
            "status",
            "status_approved",

            "city",
            "area",
            "address",
            "landmark",
            "pincode",
            "latitude",
            "longitude",
            "google_location_url",
            "ready_to_move",
            "is_under_construction",
            "total_area",
            "plot_area",
            "total_floors",
            "total_towers",
            "base_price",

            # Builder
            "builder",

            # Amenities
            "amenities",

            # Images / Videos
            "images",
            "videos",

            "rera_number",
            "rera_qr_code",
            "rera_website",
            "rera_additional_urls",

            "property_website_url",
            "possession_date",
            "completion_percentage",
            "features",

            "is_featured",
            "is_verified",
            "is_negotiable",

            "referral_code",

            "flat_types",
            "floors",
            "pricing_slabs",

            "created_at",
            "updated_at",
            "published_at",
            "expiry_date",

            # Subscription
            "source",
            "free_days",
            "free_expiry_date",
            "subscription_required",
            "subscription_active",
        ]

    def get_subscription_required(self, obj):

        return check_property_subscription(obj)
    
    
    
    
    

class FlatTypeUpdateSerializer(FlatTypeCreateSerializer):
    id = serializers.IntegerField(required=False)

    class Meta(FlatTypeCreateSerializer.Meta):
        fields = ["id"] + FlatTypeCreateSerializer.Meta.fields
        extra_kwargs = {
            name: {"required": False}
            for name in FlatTypeCreateSerializer.Meta.fields
        }


class FloorInfoUpdateSerializer(FloorInfoCreateSerializer):
    id = serializers.IntegerField(required=False)

    class Meta(FloorInfoCreateSerializer.Meta):
        fields = ["id"] + FloorInfoCreateSerializer.Meta.fields
        extra_kwargs = {
            name: {"required": False}
            for name in FloorInfoCreateSerializer.Meta.fields
        }


class PricingSlabUpdateSerializer(PricingSlabCreateSerializer):
    id = serializers.IntegerField(required=False)

    class Meta(PricingSlabCreateSerializer.Meta):
        fields = PricingSlabCreateSerializer.Meta.fields
        read_only_fields = []


class PropertyUpdateSerializer(serializers.ModelSerializer):

    amenities = serializers.PrimaryKeyRelatedField(many=True,queryset=Amenity.objects.all(),required=False)
    flat_types = FlatTypeUpdateSerializer(many=True,required=False)
    floors = FloorInfoUpdateSerializer(many=True,required=False)
    pricing_slabs = PricingSlabUpdateSerializer(many=True,required=False)
    google_location_url = serializers.CharField(required=False,allow_blank=True,allow_null=True)
    rera_website = serializers.CharField(required=False,allow_blank=True,allow_null=True)
    property_website_url = serializers.CharField(required=False,allow_blank=True,allow_null=True)

    class Meta:
        model = Property

        fields = [
            "title",
            "description",
            "property_type",
            "transaction_type",
            "property_condition",
            "status",
            "city",
            "area",
            "address",
            "landmark",
            "pincode",
            "latitude",
            "longitude",
            "google_location_url",
            "total_area",
            "plot_area",
            "total_floors",
            "total_towers",
            "builder",
            "amenities",
            "rera_number",
            "rera_qr_code",
            "rera_website",
            "rera_additional_urls",
            "property_website_url",
            "ready_to_move",
            "possession_date",
            "completion_percentage",
            "features",
            "is_featured",
            "is_verified",
            "is_negotiable",
            "referral_code",
            "flat_types",
            "floors",
            "pricing_slabs",
        ]

    @transaction.atomic
    def update(self, instance, validated_data):
        """Upsert nested units/floors/slabs. Omitted nested fields remain unchanged.

        Existing IDs must belong to this property; IDs are never reassigned.
        Floor references are floor numbers and unit references are unit names.
        """
        amenities = validated_data.pop("amenities", None)
        flat_types = validated_data.pop("flat_types", None)
        floors = validated_data.pop("floors", None)
        pricing_slabs = validated_data.pop("pricing_slabs", None)

        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()

        if amenities is not None:
            instance.amenities.set(amenities)

        for key, rows, model in (
            ("flat_types", flat_types, FlatType),
            ("floors", floors, FloorInfo),
        ):
            if rows is None:
                continue
            for source_data in rows:
                data = dict(source_data)
                record_id = data.pop("id", None)
                if record_id is not None:
                    try:
                        record = model.objects.get(pk=record_id, property=instance)
                    except model.DoesNotExist:
                        raise serializers.ValidationError({
                            key: [f"ID {record_id} does not belong to this property."]
                        })
                    for attr, value in data.items():
                        setattr(record, attr, value)
                    record.save()
                else:
                    model.objects.create(property=instance, **data)

        # Make sure newly created floors / unit types can be used by slabs.
        floor_map = {
            item.floor_number: item
            for item in FloorInfo.objects.filter(property=instance)
        }
        unit_map = {
            item.flat_type.strip().lower(): item
            for item in FlatType.objects.filter(property=instance)
        }

        if pricing_slabs is not None:
            if (instance.property_type not in FLOOR_PRICING_PROPERTY_TYPES
                    and pricing_slabs):
                raise serializers.ValidationError({
                    "pricing_slabs": "Floor pricing is not enabled for this property type."
                })

            for source_data in pricing_slabs:
                data = dict(source_data)
                record_id = data.pop("id", None)
                floor_number = data.pop("floor", None)
                unit_name = data.pop("flat_type", None)

                if record_id is not None:
                    try:
                        record = PricingSlab.objects.get(pk=record_id, property=instance)
                    except PricingSlab.DoesNotExist:
                        raise serializers.ValidationError({
                            "pricing_slabs": [f"ID {record_id} does not belong to this property."]
                        })
                else:
                    record = PricingSlab(property=instance)
                    if floor_number is None or not unit_name:
                        raise serializers.ValidationError({
                            "pricing_slabs": "New slab requires floor and flat_type."
                        })

                if floor_number is not None:
                    if floor_number not in floor_map:
                        raise serializers.ValidationError({
                            "pricing_slabs": f"Floor {floor_number} not found."
                        })
                    record.floor = floor_map[floor_number]
                if unit_name:
                    unit_key = unit_name.strip().lower()
                    if unit_key not in unit_map:
                        raise serializers.ValidationError({
                            "pricing_slabs": f"Unit type '{unit_name}' not found."
                        })
                    record.flat_type = unit_map[unit_key]

                for attr, value in data.items():
                    setattr(record, attr, value)
                record.save()

        return instance

