import Head from "next/head";
import Checkout from "../lib/checkout";

export default function Home() {
  return (
    <>
      <Head><title>Field Paper Supply</title></Head>
      <Checkout />
    </>
  );
}
