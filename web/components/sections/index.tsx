"use client";
import Home from "./home";
import Inbox from "./inbox";
import Exceptions from "./exceptions";
import Approvals from "./approvals";
import Analyst from "./analyst";
import Tickets from "./tickets";
import Calls from "./calls";
import Stock from "./stock";
import Control from "./control";
import Audit from "./audit";
import EInvoice from "./einvoice";
import Learning from "./learning";
import PackBuilder from "./packbuilder";

// Screen ids match the pack's ui.menu ids. A pack can hide screens by leaving them out of its menu.
export const Sections: Record<string, React.ComponentType> = { home: Home, inbox: Inbox, exceptions: Exceptions, approvals: Approvals, analyst: Analyst, tickets: Tickets, calls: Calls, stock: Stock, control: Control, audit: Audit, einvoice: EInvoice, learning: Learning, packbuilder: PackBuilder };
