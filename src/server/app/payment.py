import hashlib
from datetime import datetime

from fastapi import APIRouter, Request
from fastapi.templating import Jinja2Templates
from fastapi.responses import JSONResponse, RedirectResponse

import config
import constants
from models import ArrayAppend, Guild, PremiumPlan, PremiumTxn, User

# Import Cashfree modules
from cashfree_pg.api_client import Cashfree
from cashfree_pg.models.create_order_request import CreateOrderRequest
from cashfree_pg.models.customer_details import CustomerDetails
from cashfree_pg.models.order_meta import OrderMeta

router = APIRouter()
template = Jinja2Templates(directory="src/server/templates")

# Configure Cashfree SDK
Cashfree.XClientId = config.CASHFREE_CLIENT_ID
Cashfree.XClientSecret = config.CASHFREE_CLIENT_SECRET
Cashfree.XEnvironment = Cashfree.SANDBOX  # Use PRODUCTION for live environment
x_api_version = "2023-08-01"


@router.get("/getpremium")
async def get_premium(request: Request, txnId: str):
    record = await PremiumTxn.get_or_none(txnid=txnId)

    if not record:
        return {"error": "Invalid Transaction ID"}

    if record.completed_at:
        return {"error": "Transaction already completed"}

    plan = await PremiumPlan.get(pk=record.plan_id)
    
    # Create customer details for Cashfree
    customer_details = CustomerDetails(
        customer_id=str(record.user_id),
        customer_phone="9999999999",
        customer_email="user@example.com"
    )
    
    # Create order meta with return URL for redirection after payment
    order_meta = OrderMeta(
        return_url=f"{config.WEBSITE}/payment/status?order_id={{order_id}}"
    )
    
    # Create order request for Cashfree
    create_order_request = CreateOrderRequest(
        order_id=txnId,
        order_amount=plan.price,
        order_currency="INR",
        customer_details=customer_details,
        order_meta=order_meta
    )
    
    try:
        # Create payment order using Cashfree SDK
        api_response = Cashfree().PGCreateOrder(x_api_version, create_order_request, None, None)
        
        # Redirect to Cashfree payment page
        if api_response.data and api_response.data.payment_link:
            return RedirectResponse(url=api_response.data.payment_link)
        else:
            return {"error": "Failed to create payment link"}
    except Exception as e:
        return {"error": f"Payment initialization failed: {str(e)}"}


@router.get("/payment/status")
async def payment_status(request: Request, order_id: str):
    # Get payment status from Cashfree
    try:
        api_response = Cashfree().PGFetchOrder(x_api_version, order_id, None)
        
        # If payment is successful, process the premium upgrade
        if api_response.data and api_response.data.order_status == "PAID":
            result = await process_successful_payment(order_id)
            if "success" in result:
                return template.TemplateResponse("response.html", {"request": request, "success": True})
            else:
                return template.TemplateResponse("response.html", {"request": request, "success": False, "error": result.get("error", "Unknown error")})
        else:
            # Payment failed or is pending
            await PremiumTxn.get(txnid=order_id).update(
                completed_at=datetime.now(constants.IST), 
                raw_data={"status": api_response.data.order_status if api_response.data else "UNKNOWN"}
            )
            status = api_response.data.order_status if api_response.data else "UNKNOWN"
            return template.TemplateResponse(
                "response.html", 
                {"request": request, "success": False, "error": f"Payment status: {status}"}
            )
    except Exception as e:
        return template.TemplateResponse(
            "response.html", 
            {"request": request, "success": False, "error": f"Failed to fetch payment status: {str(e)}"}
        )


async def process_successful_payment(txnId: str):
    from core import bot
    
    record = await PremiumTxn.get_or_none(txnid=txnId)
    if not record:
        return {"error": "Transaction Id is invalid."}

    if record.completed_at:
        return {"error": "Transaction is already complete."}

    # Fetch payment details from Cashfree
    try:
        api_response = Cashfree().PGFetchOrder(x_api_version, txnId, None)
        payment_data = api_response.data.dict() if api_response.data else {}
    except Exception:
        payment_data = {}

    # Update transaction as completed
    await PremiumTxn.get(txnid=txnId).update(
        raw_data=payment_data, 
        completed_at=datetime.now(constants.IST)
    )
    
    u, b = await User.get_or_create(user_id=record.user_id)
    plan = await PremiumPlan.get(pk=record.plan_id)

    # Update user's premium status
    end_time = u.premium_expire_time + plan.duration if u.is_premium else datetime.now(constants.IST) + plan.duration
    await User.get(pk=u.pk).update(is_premium=True, premium_expire_time=end_time)
    await User.get(pk=u.user_id).update(made_premium=ArrayAppend("made_premium", u.user_id))

    # Dispatch premium purchase event
    bot.dispatch("premium_purchase", record.txnid)

    # Update guild premium status
    guild = await Guild.get(pk=record.guild_id)
    end_time = guild.premium_end_time + plan.duration if guild.is_premium else datetime.now(constants.IST) + plan.duration
    await Guild.get(pk=guild.pk).update(is_premium=True, premium_end_time=end_time, made_premium_by=u.user_id)

    return {"success": "Transaction was successful. Please return to Discord App."}


# Legacy endpoints for backward compatibility
@router.post("/premium_success")
async def premium_success(request: Request, txnId: str):
    return await process_successful_payment(txnId)


@router.post("/premium_failed")
async def premium_failed(request: Request, txnId: str):
    await PremiumTxn.get(txnid=txnId).update(
        completed_at=datetime.now(constants.IST), 
        raw_data={"status": "FAILED"}
    )
    return {"error": "Transaction Cancelled."}
