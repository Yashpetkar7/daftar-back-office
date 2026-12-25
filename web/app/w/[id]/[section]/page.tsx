"use client";
import { useParams } from "next/navigation";
import { Sections } from "@/components/sections";
import { Empty } from "@/components/ui";

export default function Page() {
  const { section } = useParams<{ section: string }>();
  const S = Sections[section];
  return S ? <S /> : <Empty title="This screen is not part of the active pack." />;
}
