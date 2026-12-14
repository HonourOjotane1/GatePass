import { useState } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { CheckCircle2, XCircle, Loader2, TicketCheck } from "lucide-react";
import api from "../utils/api";

const RsvpPage = () => {
  const { token: pathToken } = useParams();
  const [searchParams] = useSearchParams();

  const token =
    searchParams.get("token") ||
    searchParams.get("rsvp_token") ||
    searchParams.get("invite_token") ||
    pathToken ||
    "";

  const [selectedChoice, setSelectedChoice] = useState(null); // "confirmed" | "declined"
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState("");
  const [rsvpResult, setRsvpResult] = useState(null);

  const handleDecision = async (status) => {
    setErrorMsg("");

    if (!token) {
      setErrorMsg("Invalid or missing invite token in the link.");
      return;
    }

    setSelectedChoice(status);
    setIsSubmitting(true);

    try {
      const res = await api.post("/guests/rsvp", {
        token,
        status,
      });
      setRsvpResult(res.data || { rsvp_status: status });
    } catch (err) {
      console.error("RSVP error:", err);
      const detail = err.response?.data?.detail;
      if (typeof detail === "string") {
        setErrorMsg(detail);
      } else if (Array.isArray(detail)) {
        setErrorMsg(detail.map((item) => item.msg).join(" | "));
      } else {
        setErrorMsg("Could not record your response. Please try again.");
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  const finalStatus = rsvpResult?.rsvp_status || selectedChoice;
  const isConfirmed = finalStatus === "confirmed" || finalStatus === "checked_in";
  const guestName =
    [rsvpResult?.first_name, rsvpResult?.last_name].filter(Boolean).join(" ") ||
    rsvpResult?.email;

  return (
    <div className="min-h-screen bg-[#F9FAFB] px-4 py-12 flex items-center justify-center font-poppins text-slate-800">
      <div className="w-full max-w-md bg-white rounded-3xl border border-slate-100 shadow-sm p-8 sm:p-10 text-center">
        <div className="flex items-center justify-center gap-2 mb-6">
          <div className="w-10 h-10 rounded-2xl bg-[#6B4EFF]/10 text-[#6B4EFF] flex items-center justify-center">
            <TicketCheck size={20} />
          </div>
          <span className="text-sm font-bold uppercase tracking-wider text-[#6B4EFF]">
            Event Invitation
          </span>
        </div>

        {rsvpResult ? (
          <div className="animate-in fade-in duration-300">
            <div className="flex justify-center mb-5">
              {isConfirmed ? (
                <div className="w-20 h-20 rounded-full bg-emerald-50 text-emerald-500 flex items-center justify-center">
                  <CheckCircle2 size={44} />
                </div>
              ) : (
                <div className="w-20 h-20 rounded-full bg-red-50 text-red-500 flex items-center justify-center">
                  <XCircle size={44} />
                </div>
              )}
            </div>

            <h1 className="text-2xl font-bold text-slate-900 mb-2">
              {isConfirmed ? "Invitation Confirmed" : "Invitation Declined"}
            </h1>
            <p className="text-sm text-slate-500 mb-6">
              {isConfirmed
                ? `We've confirmed your spot${guestName ? `, ${guestName}` : ""}.`
                : `We've recorded that you won't be able to attend${guestName ? `, ${guestName}` : ""}.`}
            </p>

            <button
              type="button"
              onClick={() => {
                setRsvpResult(null);
                setSelectedChoice(null);
              }}
              className="text-xs font-semibold text-[#6B4EFF] hover:underline cursor-pointer"
            >
              Change response
            </button>
          </div>
        ) : (
          <div>
            <h1 className="text-2xl font-bold text-slate-900 mb-2">
              Do you accept this invitation?
            </h1>
            <p className="text-sm text-slate-400 mb-8">
              Select whether you would like to accept or decline the event invite.
            </p>

            {errorMsg && (
              <div className="mb-6 p-3.5 rounded-xl bg-red-50 border border-red-200 text-red-600 text-xs sm:text-sm">
                {errorMsg}
              </div>
            )}

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <button
                type="button"
                disabled={isSubmitting}
                onClick={() => handleDecision("confirmed")}
                className="w-full py-3.5 px-5 rounded-xl bg-[#6B4EFF] hover:bg-[#583DD9] text-white font-bold text-sm flex items-center justify-center gap-2 shadow-sm hover:shadow-md transition-all cursor-pointer disabled:opacity-60"
              >
                {isSubmitting && selectedChoice === "confirmed" ? (
                  <Loader2 size={18} className="animate-spin" />
                ) : (
                  <CheckCircle2 size={18} />
                )}
                Accept Invite
              </button>

              <button
                type="button"
                disabled={isSubmitting}
                onClick={() => handleDecision("declined")}
                className="w-full py-3.5 px-5 rounded-xl border-2 border-red-500 text-red-500 hover:bg-red-50 font-bold text-sm flex items-center justify-center gap-2 transition-all cursor-pointer disabled:opacity-60"
              >
                {isSubmitting && selectedChoice === "declined" ? (
                  <Loader2 size={18} className="animate-spin" />
                ) : (
                  <XCircle size={18} />
                )}
                Deny Invite
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
};

export default RsvpPage;
