"""Import every model module here so Base.metadata sees all tables
(needed by tests' create_all() and by Alembic's autogenerate). Lives
outside all ten context packages, like app.main and app.db — nothing but
this composition role.
"""

from app.aftersales.models.due_date import ServiceDueDate, ServiceDueKind
from app.aftersales.models.order_planning import (
    ServiceOrderBooking,
    ServiceOrderBookingRelease,
    ServiceOrderNoShow,
    ServiceOrderWorkEnd,
    ServiceOrderWorkFollow,
)
from app.aftersales.models.service_billing import (
    ServiceOrderBillingInvoice,
    ServiceOrderBillingPackage,
    ServiceOrderBillingWithdrawal,
    ServiceOrderTimeToBill,
)
from app.aftersales.models.service_clock import ServiceOrderClock, ServiceOrderClockCorrection
from app.aftersales.models.service_order import (
    ServiceOrder,
    ServiceOrderJob,
    ServiceOrderJobAnswer,
    ServiceOrderJobAnswerLine,
    ServiceOrderPosition,
    ServiceOrderQualityCheck,
)
from app.aftersales.models.service_package import ServicePackage, ServicePackagePosition
from app.aftersales.models.service_quick_choice import ServiceQuickChoice, ServiceQuickChoiceEntry
from app.aftersales.models.service_stay import ServiceOrderStay, ServiceOrderWorkshopStatus, ServiceStay
from app.aftersales.models.stay_payment import ServiceStayPayment
from app.aftersales.models.work_needs import (
    ServiceOrderJobQualification,
    ServicePackageQualification,
    ServiceWorkKind,
    ServiceWorkKindQualification,
)
from app.contact.models.contact import (
    Contact,
    ContactAddress,
    ContactGroupAssignment,
    ContactRoleAssignment,
    ContactTag,
)
from app.contact.models.legal_basis import LegalBasis
from app.contact.models.stock_item_booking import StockItemBooking
from app.contact.models.vehicle_party import VehicleParty
from app.core.audit_model import AuditEvent
from app.core.daily_scheduler_model import DailyJobRun
from app.core.due_work_model import DueWork, WorkerHeartbeat
from app.core.idempotency_model import IdempotencyRecord
from app.core.outbox_model import OutboxMessage
from app.core.processed_event_model import ProcessedEvent
from app.core.reconciliation_model import ReconciliationOrphan, ReconciliationRun
from app.integration.models.ai_prompt import IntegrationAiPrompt
from app.integration.models.call_log import IntegrationCallLog
from app.integration.models.call_payload import IntegrationCallPayload
from app.integration.models.caption import IntegrationProviderCaption, IntegrationProviderCaptionFetch
from app.integration.models.connection import IntegrationConnection
from app.integration.models.entitlement import IntegrationEntitlement, IntegrationEntitlementProbe
from app.integration.models.google_business_profile import (
    GbpDriftCheck,
    GbpLinkState,
    GbpLocationBinding,
    GbpPhotoJob,
    GbpPhotoUpload,
    GbpPushState,
)
from app.integration.models.mail import MailLinkState, MessageDelivery, SendingIdentity
from app.integration.models.notification import IntegrationNotification
from app.integration.models.provider import IntegrationProvider
from app.integration.models.secret_ref import IntegrationSecretRef
from app.inventory.models.cancelled_contract import InventoryCancelledContract
from app.inventory.models.marketplace_feed_due import MarketplaceFeedDue
from app.inventory.models.sales_contract import InventorySalesContract, InventorySalesContractBackfill
from app.inventory.models.stock_item import StockItem, StockNumberSequence
from app.inventory.models.stock_item_ledger import StockItemLedger
from app.inventory.models.stock_item_option import StockItemOption
from app.inventory.models.stock_item_publishing import StockItemMedia, StockItemPublishing
from app.inventory.models.stock_item_purchase_draft import StockItemPurchaseDraft
from app.inventory.models.website_listing import StockItemWebsiteListing
from app.parts.models.article import Article as PartsArticle
from app.parts.models.article import ArticleAlternative as PartsArticleAlternative
from app.parts.models.article import ArticleSupplierNumber as PartsArticleSupplierNumber
from app.parts.models.article_location import ArticleLocation as PartsArticleLocation
from app.parts.models.article_location import ArticlePrice as PartsArticlePrice
from app.parts.models.article_location import PartsLocation
from app.parts.models.master_data import ArticleGroup, Reason, Unit
from app.parts.models.purchase import (
    PartsPurpose,
    PartWithoutOrder,
    PurchaseMovement,
    PurchaseOrder,
    PurchaseOrderLine,
    PurchaseShare,
)
from app.parts.models.starting_set import StartingSet as PartsStartingSet
from app.parts.models.stock import Stock as PartsStock
from app.parts.models.stock import StockMovement as PartsStockMovement
from app.parts.models.supplier import Supplier as PartsSupplier
from app.planning.models.booking import Booking, BookingResource, OverruledWarning
from app.planning.models.fixed_break import FixedBreak
from app.planning.models.lists import Qualification, TechnicianType, WorkplaceType
from app.planning.models.person_absence import PersonAbsence
from app.planning.models.person_hours import PersonHours
from app.planning.models.resource import Resource, ResourceDepartment, ResourceQualification
from app.planning.models.starting_set import StartingSet
from app.platform.administration.models.dealership_reset import TestDealershipReset
from app.platform.administration.models.export_job import ExportJob
from app.platform.administration.models.setup_checklist import SetupChecklistRegression
from app.platform.administration.models.status_page import PlatformStatusIncident, StatusItemState
from app.platform.documents.models.document_link import DocumentLink
from app.platform.documents.models.document_template import DocumentTemplate
from app.platform.documents.models.standard_text import StandardText
from app.platform.identity.models.auth_event import AuthEvent
from app.platform.identity.models.auth_session import AuthSession
from app.platform.identity.models.auth_token import AuthToken
from app.platform.identity.models.connected_account import UserConnectedAccount
from app.platform.identity.models.credential import Credential
from app.platform.identity.models.dealership_auth_config import DealershipAuthConfig
from app.platform.identity.models.dealership_membership import DealershipMembership
from app.platform.identity.models.legal import LegalAcceptance, LegalDocument
from app.platform.identity.models.mfa import MfaPasskey, MfaRecoveryCode, MfaTotp
from app.platform.identity.models.notification import (
    Notification,
    NotificationEvent,
    PushSubscription,
    UserNotificationPreference,
)
from app.platform.identity.models.support_session import SupportSession
from app.platform.identity.models.user import User
from app.platform.identity.models.user_labour_category import UserLabourCategory
from app.platform.identity.models.user_location import UserLocation
from app.platform.identity.models.user_preference import UserPreference
from app.platform.organisation.models.branding_asset import BrandingAsset
from app.platform.organisation.models.contact_group import DealershipContactGroup
from app.platform.organisation.models.dealership import DealerGroup, Dealership, Location
from app.platform.organisation.models.dealership_bank_account import DealershipBankAccount
from app.platform.organisation.models.dealership_settings import DealershipSettings
from app.platform.organisation.models.holiday_calendar import Holiday, HolidayCalendar
from app.platform.organisation.models.labour_rate import LabourRate, LabourRateAgreement, LabourRateCategory
from app.platform.organisation.models.location_schedule import LocationClosure, LocationOpeningHours
from app.platform.organisation.models.module_entitlement import ModuleEntitlement
from app.platform.organisation.models.number_range import NumberRange, NumberRangeConfirmation
from app.platform.organisation.models.publishing_profile import LocationLeadRouting, PublishingProfile
from app.platform.organisation.models.role_read_access import RoleReadAccess
from app.platform.organisation.models.setting_value import SettingValue, SettingValueChange
from app.platform.reference.models.reference_data import ReferenceList, ReferenceValue
from app.platform.reference.models.ui_translation import MissingTranslation, UiTranslation, UiTranslationRevision
from app.reporting.models.public_stock_listing import PublicStockListing
from app.sales.models.contract import SalesContract
from app.sales.models.contract_deposit_agreement import SalesContractDepositAgreement
from app.sales.models.contract_handover import SalesContractHandover
from app.sales.models.contract_registration import SalesContractRegistration, SalesContractRegistrationPoint
from app.sales.models.deal import SalesDeal, SalesNumberSequence
from app.sales.models.document import SalesDocument
from app.sales.models.handover_trial import SalesHandoverTrialSample
from app.sales.models.line_item import SalesLineItem
from app.sales.models.offer import SalesOffer
from app.sales.models.stock_item_purchase import SalesStockItemPurchase
from app.sales.models.version import SalesContractVersion, SalesOfferVersion
from app.valuation.models.contract_carry import ValuationContractCarry
from app.valuation.models.deduction_preset import ValuationDeductionPreset
from app.valuation.models.valuation import (
    Valuation,
    ValuationDeduction,
    ValuationNumberSequence,
    ValuationProviderQuote,
)
from app.vehicle.models.catalogue import (
    Brand,
    ModelGroup,
    ModelVariant,
    TypeApproval,
    VariantOption,
    VariantOptionEquipmentFeature,
    VariantPrice,
    VariantTypeApproval,
)
from app.vehicle.models.catalogue_mirror import ColourCache, ImageRef, TyreSpecCache, VariantDetailState
from app.vehicle.models.catalogue_tree import CatalogueBrandList, CatalogueTreeSnapshot, CatalogueTreeVersion
from app.vehicle.models.configuration import (
    VehicleConfiguration,
    VehicleConfigurationOption,
    VehicleConfigurationOptionFeature,
)
from app.vehicle.models.energy_rating import ModelVariantEnergyLabel, ModelVariantEnergyRating
from app.vehicle.models.group_vehicle import GroupVehicle, GroupVehicleFill
from app.vehicle.models.plate import DealerPlate, DealerPlateAssignment, VehiclePlate
from app.vehicle.models.plate_lookup_cache import PlateLookupCacheEntry
from app.vehicle.models.provider import (
    MappingGap,
    ProviderCodeMap,
    ProviderEntityRef,
    VariantOptionProviderCode,
    VariantProviderCode,
)
from app.vehicle.models.sale_plate import VehicleSalePlate
from app.vehicle.models.stock_holding import VehicleStockHolding
from app.vehicle.models.vehicle_history import VehicleAccessory, VehicleOdometerReading
from app.vehicle.models.vehicle_history import VehicleCustodyEvent as VehicleMdmCustodyEvent
from app.vehicle.models.vehicle_mdm import VehicleMdm, VehicleNumberSequence
from app.worktime.models.absence import WorktimeAbsence, WorktimeAbsenceChange, WorktimeAbsenceHistory
from app.worktime.models.break_history import WorktimeBreakMark, WorktimeBreakState
from app.worktime.models.category import WorktimeAbsenceCategory, WorktimeStartingSet
from app.worktime.models.fixed_break import WorktimeBreak
from app.worktime.models.pattern import WorktimePattern, WorktimePatternDay
from app.worktime.models.person import WorktimePerson
from app.worktime.models.presence import WorktimePresence, WorktimePresenceCorrection
from app.worktime.models.template import WorktimeTemplate, WorktimeTemplateDay

__all__ = [
    "ArticleGroup",
    "AuditEvent",
    "AuthEvent",
    "AuthSession",
    "AuthToken",
    "Booking",
    "BookingResource",
    "Brand",
    "BrandingAsset",
    "CatalogueBrandList",
    "CatalogueTreeSnapshot",
    "CatalogueTreeVersion",
    "ColourCache",
    "Contact",
    "ContactAddress",
    "ContactGroupAssignment",
    "ContactRoleAssignment",
    "ContactTag",
    "Credential",
    "DailyJobRun",
    "DealerGroup",
    "DealerPlate",
    "DealerPlateAssignment",
    "Dealership",
    "DealershipAuthConfig",
    "DealershipBankAccount",
    "DealershipContactGroup",
    "DealershipMembership",
    "DealershipSettings",
    "DocumentLink",
    "DocumentTemplate",
    "DueWork",
    "ExportJob",
    "FixedBreak",
    "GbpDriftCheck",
    "GbpLinkState",
    "GbpLocationBinding",
    "GbpPhotoJob",
    "GbpPhotoUpload",
    "GbpPushState",
    "GroupVehicle",
    "GroupVehicleFill",
    "Holiday",
    "HolidayCalendar",
    "IdempotencyRecord",
    "ImageRef",
    "IntegrationAiPrompt",
    "IntegrationCallLog",
    "IntegrationCallPayload",
    "IntegrationConnection",
    "IntegrationEntitlement",
    "IntegrationEntitlementProbe",
    "IntegrationNotification",
    "IntegrationProvider",
    "IntegrationProviderCaption",
    "IntegrationProviderCaptionFetch",
    "IntegrationSecretRef",
    "InventoryCancelledContract",
    "InventorySalesContract",
    "InventorySalesContractBackfill",
    "LabourRate",
    "LabourRateAgreement",
    "LabourRateCategory",
    "LegalAcceptance",
    "LegalBasis",
    "LegalDocument",
    "Location",
    "LocationClosure",
    "LocationLeadRouting",
    "LocationOpeningHours",
    "MailLinkState",
    "MappingGap",
    "MarketplaceFeedDue",
    "MessageDelivery",
    "MfaPasskey",
    "MfaRecoveryCode",
    "MfaTotp",
    "MissingTranslation",
    "ModelGroup",
    "ModelVariant",
    "ModelVariantEnergyLabel",
    "ModelVariantEnergyRating",
    "ModuleEntitlement",
    "Notification",
    "NotificationEvent",
    "NumberRange",
    "NumberRangeConfirmation",
    "OutboxMessage",
    "OverruledWarning",
    "PartWithoutOrder",
    "PartsArticle",
    "PartsArticleAlternative",
    "PartsArticleLocation",
    "PartsArticlePrice",
    "PartsArticleSupplierNumber",
    "PartsLocation",
    "PartsPurpose",
    "PartsStartingSet",
    "PartsStock",
    "PartsStockMovement",
    "PartsSupplier",
    "PersonAbsence",
    "PersonHours",
    "PlateLookupCacheEntry",
    "PlatformStatusIncident",
    "ProcessedEvent",
    "ProviderCodeMap",
    "ProviderEntityRef",
    "PublicStockListing",
    "PublishingProfile",
    "PurchaseMovement",
    "PurchaseOrder",
    "PurchaseOrderLine",
    "PurchaseShare",
    "PushSubscription",
    "Qualification",
    "Reason",
    "ReconciliationOrphan",
    "ReconciliationRun",
    "ReferenceList",
    "ReferenceValue",
    "Resource",
    "ResourceDepartment",
    "ResourceQualification",
    "RoleReadAccess",
    "SalesContract",
    "SalesContractDepositAgreement",
    "SalesContractHandover",
    "SalesContractRegistration",
    "SalesContractRegistrationPoint",
    "SalesContractVersion",
    "SalesDeal",
    "SalesDocument",
    "SalesHandoverTrialSample",
    "SalesLineItem",
    "SalesNumberSequence",
    "SalesOffer",
    "SalesOfferVersion",
    "SalesStockItemPurchase",
    "SendingIdentity",
    "ServiceDueDate",
    "ServiceDueKind",
    "ServiceOrder",
    "ServiceOrderBillingInvoice",
    "ServiceOrderBillingPackage",
    "ServiceOrderBillingWithdrawal",
    "ServiceOrderBooking",
    "ServiceOrderBookingRelease",
    "ServiceOrderClock",
    "ServiceOrderClockCorrection",
    "ServiceOrderJob",
    "ServiceOrderJobAnswer",
    "ServiceOrderJobAnswerLine",
    "ServiceOrderJobQualification",
    "ServiceOrderNoShow",
    "ServiceOrderPosition",
    "ServiceOrderQualityCheck",
    "ServiceOrderStay",
    "ServiceOrderTimeToBill",
    "ServiceOrderWorkEnd",
    "ServiceOrderWorkFollow",
    "ServiceOrderWorkshopStatus",
    "ServicePackage",
    "ServicePackagePosition",
    "ServicePackageQualification",
    "ServiceQuickChoice",
    "ServiceQuickChoiceEntry",
    "ServiceStay",
    "ServiceStayPayment",
    "ServiceWorkKind",
    "ServiceWorkKindQualification",
    "SettingValue",
    "SettingValueChange",
    "SetupChecklistRegression",
    "StandardText",
    "StartingSet",
    "StatusItemState",
    "StockItem",
    "StockItemBooking",
    "StockItemLedger",
    "StockItemMedia",
    "StockItemOption",
    "StockItemPublishing",
    "StockItemPurchaseDraft",
    "StockItemWebsiteListing",
    "StockNumberSequence",
    "SupportSession",
    "TechnicianType",
    "TestDealershipReset",
    "TypeApproval",
    "TyreSpecCache",
    "UiTranslation",
    "UiTranslationRevision",
    "Unit",
    "User",
    "UserConnectedAccount",
    "UserLabourCategory",
    "UserLocation",
    "UserNotificationPreference",
    "UserPreference",
    "Valuation",
    "ValuationContractCarry",
    "ValuationDeduction",
    "ValuationDeductionPreset",
    "ValuationNumberSequence",
    "ValuationProviderQuote",
    "VariantDetailState",
    "VariantOption",
    "VariantOptionEquipmentFeature",
    "VariantOptionProviderCode",
    "VariantPrice",
    "VariantProviderCode",
    "VariantTypeApproval",
    "VehicleAccessory",
    "VehicleConfiguration",
    "VehicleConfigurationOption",
    "VehicleConfigurationOptionFeature",
    "VehicleMdm",
    "VehicleMdmCustodyEvent",
    "VehicleNumberSequence",
    "VehicleOdometerReading",
    "VehicleParty",
    "VehiclePlate",
    "VehicleSalePlate",
    "VehicleStockHolding",
    "WorkerHeartbeat",
    "WorkplaceType",
    "WorktimeAbsence",
    "WorktimeAbsenceCategory",
    "WorktimeAbsenceChange",
    "WorktimeAbsenceHistory",
    "WorktimeBreak",
    "WorktimeBreakMark",
    "WorktimeBreakState",
    "WorktimePattern",
    "WorktimePatternDay",
    "WorktimePerson",
    "WorktimePresence",
    "WorktimePresenceCorrection",
    "WorktimeStartingSet",
    "WorktimeTemplate",
    "WorktimeTemplateDay",
]
