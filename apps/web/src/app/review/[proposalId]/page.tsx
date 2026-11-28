import React from "react";
import { PaymentReviewView } from "@/components/review/PaymentReviewView";

export default async function ReviewProposalPage({
  params,
}: {
  params: Promise<{ proposalId: string }>;
}) {
  const { proposalId } = await params;
  return <PaymentReviewView proposalId={decodeURIComponent(proposalId)} />;
}
