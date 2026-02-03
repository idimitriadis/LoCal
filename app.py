import streamlit as st
import pandas as pd
from decimal import Decimal, ROUND_HALF_UP, getcontext
import hmac

getcontext().prec = 28


# ----------------------------
# Money helpers
# ----------------------------
def D(x) -> Decimal:
    return Decimal(str(x))

def eur(x: Decimal) -> str:
    x = x.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    s = f"{x:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{s}€"

def build_schedule(total_months: int, first_payment: Decimal, regular_payment: Decimal):
    # Month 1 special, Month 2..N regular
    return [first_payment] + [regular_payment] * (total_months - 1)


# ----------------------------
# Auth (single secret passphrase)
# ----------------------------
def password_gate() -> bool:
    """
    Password stored in Streamlit secrets (NOT in repo).
    Uses constant-time compare.
    """
    if "authenticated" not in st.session_state:
        st.session_state.authenticated = False

    if st.session_state.authenticated:
        return True

    st.title("Private Loan Calculator")
    st.write("Enter the passphrase to continue.")

    pw = st.text_input("Passphrase", type="password")
    if st.button("Login"):
        expected = st.secrets.get("APP_PASSPHRASE", "")
        if expected and hmac.compare_digest(pw, expected):
            st.session_state.authenticated = True
            st.rerun()
        else:
            st.error("Wrong passphrase.")
    return False


# ----------------------------
# Core analysis
# ----------------------------
def analyze(
    loan_amount: Decimal,
    renovation_spent: Decimal,
    total_months: int,
    first_payment: Decimal,
    regular_payment: Decimal,
    already_paid_amounts: list[Decimal],   # user editable
):
    schedule = build_schedule(total_months, first_payment, regular_payment)

    # Apply renovation first
    rows = []
    bal = loan_amount - renovation_spent
    rows.append({
        "Month": 0,
        "Scheduled payment": D("0"),
        "Actual payment": D("0"),
        "Loan-cash before": loan_amount,
        "Renovation spent": renovation_spent,
        "Personal money needed": D("0"),
        "Loan-cash after": bal,
        "Note": "After renovation"
    })

    first_need_month = None
    shortfall_that_month = D("0")

    for m in range(1, total_months + 1):
        scheduled = schedule[m - 1]

        if m <= len(already_paid_amounts):
            actual = already_paid_amounts[m - 1]
            note = "Already paid (edited)"
        else:
            actual = scheduled
            note = "Future (scheduled)"

        before = bal

        if before >= actual:
            personal = D("0")
            after = before - actual
        else:
            # loan cash covers what it can, personal covers the rest
            personal = actual - before if before > 0 else actual
            after = D("0")

        if first_need_month is None and personal > 0:
            first_need_month = m
            shortfall_that_month = personal

        rows.append({
            "Month": m,
            "Scheduled payment": scheduled,
            "Actual payment": actual,
            "Loan-cash before": before,
            "Renovation spent": D("0"),
            "Personal money needed": personal,
            "Loan-cash after": after,
            "Note": note
        })

        bal = after

    # Status
    if first_need_month is None:
        status = "loan_cash_covers_all_payments"
    elif first_need_month <= len(already_paid_amounts):
        status = "already_needed_personal_money"
    else:
        status = "will_need_personal_money"

    # “Months left from now until the loan stops paying itself”
    # Define "now" as right after you’ve paid len(already_paid_amounts) installments.
    if first_need_month is None:
        months_left = None  # never happens within schedule
    else:
        months_left = max(0, first_need_month - len(already_paid_amounts))

    # Totals (implied interest still based on scheduled plan, not your edited early payments)
    total_repaid_scheduled = sum(schedule, D("0"))
    total_interest_implied = total_repaid_scheduled - loan_amount

    return {
        "status": status,
        "first_need_month": first_need_month,
        "shortfall_that_month": shortfall_that_month,
        "months_left_until_need": months_left,
        "ending_balance": bal,
        "total_repaid_scheduled": total_repaid_scheduled,
        "total_interest_implied": total_interest_implied,
        "rows": rows,
    }


def rows_pretty(rows):
    df = pd.DataFrame(rows)
    money_cols = [
        "Scheduled payment", "Actual payment",
        "Loan-cash before", "Renovation spent",
        "Personal money needed", "Loan-cash after"
    ]
    for c in money_cols:
        df[c] = df[c].apply(eur)
    return df


# ----------------------------
# App UI
# ----------------------------
def main():
    st.set_page_config(page_title="Private Loan Calculator", layout="wide")

    # Login gate first (before revealing anything)
    if not password_gate():
        st.stop()

    # Load private parameters from secrets (NOT repo)
    # NOTE: Do not print these values anywhere.
    cfg = st.secrets.get("PRIVATE_LOAN", {})
    try:
        loan_amount = D(cfg["loan_amount"])
        total_months = int(cfg["total_months"])
        first_payment = D(cfg["first_payment"])
        regular_payment = D(cfg["regular_payment"])
    except Exception:
        st.error("Loan configuration is missing or invalid in Streamlit secrets.")
        st.stop()

    st.title("Loan “Pays Itself” Calculator (private)")

    with st.sidebar:
        st.header("Inputs")
        renovation_cost = st.number_input(
            "Renovation cost (€)",
            min_value=0.0,
            step=100.0,
            value=0.0,
            format="%.2f",
        )

        st.divider()
        st.subheader("Already-paid installments (editable)")
        st.caption("Set how many months you have paid, and edit the paid amounts.")

        paid_months = st.number_input(
            "How many installments already paid?",
            min_value=0,
            max_value=total_months,
            value=2,
            step=1,
        )

        # Build an editable table with paid amounts (defaults: scheduled values, but not shown outside editor)
        schedule = build_schedule(total_months, first_payment, regular_payment)
        default_paid = [float(schedule[i]) for i in range(paid_months)]

        if "paid_df" not in st.session_state or st.session_state.get("paid_df_len") != paid_months:
            st.session_state.paid_df = pd.DataFrame({
                "Month": list(range(1, paid_months + 1)),
                "Paid amount (€)": default_paid
            })
            st.session_state.paid_df_len = paid_months

        paid_df = st.data_editor(
            st.session_state.paid_df,
            width='stretch',
            hide_index=True,
            disabled=["Month"],
            column_config={
                "Paid amount (€)": st.column_config.NumberColumn(
                    "Paid amount (€)", min_value=0.0, step=10.0, format="%.2f"
                )
            }
        )

        show_table = st.checkbox("Show month-by-month table", value=True)

        st.divider()
        if st.button("Logout"):
            st.session_state.authenticated = False
            st.rerun()

    # Convert user inputs
    renovation_spent = D(renovation_cost)
    already_paid_amounts = [D(x) for x in paid_df["Paid amount (€)"].tolist()]

    result = analyze(
        loan_amount=loan_amount,
        renovation_spent=renovation_spent,
        total_months=total_months,
        first_payment=first_payment,
        regular_payment=regular_payment,
        already_paid_amounts=already_paid_amounts,
    )

    st.subheader("Results")

    c1, c2, c3 = st.columns(3)
    c1.metric("Renovation spent", eur(renovation_spent))
    c2.metric("Total repaid (scheduled)", eur(result["total_repaid_scheduled"]))
    c3.metric("Total interest (implied by schedule)", eur(result["total_interest_implied"]))

    status = result["status"]
    first_need = result["first_need_month"]
    months_left = result["months_left_until_need"]

    if status == "loan_cash_covers_all_payments":
        st.success("Loan cash (after renovation + your edited paid installments) covers all installments.")
        st.write(f"Cash left after last installment: **{eur(result['ending_balance'])}**")
        st.write("Months left until the loan stops paying itself: **Never (within this schedule)**")
    elif status == "already_needed_personal_money":
        st.error("You already needed personal money within the installments you marked as already paid.")
        st.write(f"First month needing personal money: **Month {first_need}**")
        st.write(f"Shortfall in that month: **{eur(result['shortfall_that_month'])}**")
        st.write("Months left until the loan stops paying itself: **0**")
    else:
        st.warning("At some point the loan will stop paying itself and you’ll need personal money.")
        st.write(f"First month needing personal money: **Month {first_need}**")
        st.write(f"Shortfall in that month: **{eur(result['shortfall_that_month'])}**")
        st.write(f"Months left from now (after your paid months) until that point: **{months_left}**")

        # show loan-cash right before the first-need month without exposing original loan params
        row = next(r for r in result["rows"] if r["Month"] == first_need)
        st.write(f"Loan-cash available right before month {first_need}: **{eur(row['Loan-cash before'])}**")

    if show_table:
        st.subheader("Month-by-month breakdown")
        st.dataframe(rows_pretty(result["rows"]), width='stretch')

        raw_df = pd.DataFrame(result["rows"])
        csv_bytes = raw_df.to_csv(index=False).encode("utf-8")
        st.download_button(
            "Download raw CSV",
            data=csv_bytes,
            file_name="loan_breakdown.csv",
            mime="text/csv",
        )


if __name__ == "__main__":
    main()
