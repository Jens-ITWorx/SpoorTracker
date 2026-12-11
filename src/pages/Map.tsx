"use client";

import React from "react";
import LiveMap from "@/components/dashboard/LiveMap";

const MapPage = () => {
  return (
    <div className="spoor-page spoor-map-page">
      <h1 className="sr-only">Live kaart</h1>
      <LiveMap fullPage />
    </div>
  );
};

export default MapPage;
