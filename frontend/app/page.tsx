"use client"

import { ChartTooltipContent } from "@/components/ui/chart"
import { ChartTooltip } from "@/components/ui/chart"
import { ChartContainer } from "@/components/ui/chart"
import { useState, useMemo } from "react"
import { useTrafficData } from "@/hooks/use-traffic-data"
import { trafficApi } from "@/lib/api"
import {
  CalendarDays,
  MapPin,
  Download,
  RefreshCw,
  TrendingUp,
  Car,
  Clock,
  Activity,
  Layers,
  ChevronDown,
  ChevronUp,
  X,
} from "lucide-react"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Button } from "@/components/ui/button"
import { Badge } from "@/components/ui/badge"
import {
  BarChart,
  Bar,
  PieChart,
  Pie,
  Cell,
  XAxis,
  YAxis,
  ResponsiveContainer,
} from "recharts"

const availableLanes = [
  { id: "all", name: "All Lanes" },
  { id: "lane1", name: "Lane 1" },
  { id: "lane2", name: "Lane 2" },
  { id: "lane3", name: "Lane 3" },
  { id: "lane4", name: "Lane 4" },
]

// Vehicle type breakdown data structure
interface VehicleBreakdown {
  timeSlot: string
  lane: string
  direction: string
  totalCount: number
  breakdown: {
    name: string
    count: number
    percentage: number
    color: string
  }[]
}

export default function SmartCameraDashboard() {
  const [selectedLanes, setSelectedLanes] = useState(["all"])
  const [selectedLocation, setSelectedLocation] = useState("intersection-1")
  const [selectedPeriod, setSelectedPeriod] = useState("15m")
  const [showLanesDropdown, setShowLanesDropdown] = useState(false)
  const [isTurnCountsExpanded, setIsTurnCountsExpanded] = useState(false)
  const [showBreakdownModal, setShowBreakdownModal] = useState(false)
  const [selectedBreakdown, setSelectedBreakdown] = useState<VehicleBreakdown | null>(null)

  // Fetch traffic data from API
  const { data: trafficData, loading, error, lastUpdated, refetch } = useTrafficData()
  const [isRefreshing, setIsRefreshing] = useState(false)

  // Turn counts data - using real lane data since turn direction detection is not yet implemented
  const turnCountsData = useMemo(() => {
    if (!trafficData) return []
    
    return Object.entries(trafficData.lane_metrics).map(([laneId, metrics]) => ({
      id: parseInt(laneId),
      primaryLane: `Lane ${laneId}`,
      direction: "All Directions", // Future: implement turn direction detection
      totalCount: metrics.count,
      percentage: Math.round((metrics.count / trafficData.total_vehicles) * 100),
      vehicleBreakdown: metrics.vehicle_types,
    }))
  }, [trafficData])

  const handleRefresh = async () => {
    setIsRefreshing(true)
    try {
      await refetch()
    } finally {
      setIsRefreshing(false)
    }
  }

  // Transform API data for charts based on selected lanes
  const chartData = useMemo(() => {
    if (!trafficData) {
      return {
        vehicleTypeData: [],
        totalVehicles: 0,
        totalFlowRate: 0,
        avgSpeed: 0,
        occupancyRate: 0,
        vehicleDensity: 0,
        avgHeadway: 0,
        avgGap: 0,
        vehicleLengthData: [],
        avgVehicleLength: 0,
        roadOccupancy: 0,
      }
    }

    const vehicleTypeData = trafficApi.transformVehicleTypesForChart(trafficData.lane_metrics, selectedLanes)
    const vehicleLengthData = trafficApi.transformVehicleLengthData(trafficData.lane_metrics, selectedLanes)
    
    // Calculate metrics for selected lanes
    const filteredLanes = Object.entries(trafficData.lane_metrics)
      .filter(([laneId]) => selectedLanes.includes('all') || selectedLanes.includes(`lane${laneId}`))
    
    const totalVehicles = selectedLanes.includes('all') 
      ? trafficData.total_vehicles 
      : filteredLanes.reduce((sum, [, metrics]) => sum + metrics.count, 0)
    
    const totalFlowRate = selectedLanes.includes('all')
      ? filteredLanes.reduce((sum, [, metrics]) => sum + metrics.flow_rate, 0)
      : filteredLanes.reduce((sum, [, metrics]) => sum + metrics.flow_rate, 0) / Math.max(filteredLanes.length, 1)
    
    const avgSpeed = filteredLanes.length > 0 
      ? filteredLanes.reduce((sum, [, metrics]) => sum + Math.abs(metrics.speed_sum / metrics.count || 0), 0) / filteredLanes.length
      : 0
    
    const occupancyRate = filteredLanes.length > 0
      ? filteredLanes.reduce((sum, [, metrics]) => sum + metrics.occupancy_rate, 0) / filteredLanes.length
      : 0
    
    const vehicleDensity = filteredLanes.length > 0
      ? filteredLanes.reduce((sum, [, metrics]) => sum + metrics.vehicle_density, 0) / filteredLanes.length
      : 0
    
    const avgHeadway = filteredLanes.length > 0
      ? filteredLanes.reduce((sum, [, metrics]) => sum + (metrics.avg_headway || 0), 0) / filteredLanes.length
      : 0
    
    const avgGap = filteredLanes.length > 0
      ? filteredLanes.reduce((sum, [, metrics]) => sum + (metrics.avg_gap || 0), 0) / filteredLanes.length
      : 0
    
    const avgVehicleLength = filteredLanes.length > 0
      ? filteredLanes.reduce((sum, [, metrics]) => sum + (metrics.avg_vehicle_length || 0), 0) / filteredLanes.length
      : 0
    
    const roadOccupancy = filteredLanes.length > 0
      ? filteredLanes.reduce((sum, [, metrics]) => sum + (metrics.road_occupancy || 0), 0) / filteredLanes.length
      : 0

    return {
      vehicleTypeData,
      totalVehicles,
      totalFlowRate: Math.round(totalFlowRate),
      avgSpeed: Math.round(avgSpeed),
      occupancyRate: Math.round(occupancyRate),
      vehicleDensity: Math.round(vehicleDensity * 10) / 10,
      avgHeadway,
      avgGap,
      vehicleLengthData,
      avgVehicleLength,
      roadOccupancy: Math.round(roadOccupancy),
    }
  }, [trafficData, selectedLanes])

  // Generate headway distribution data
  const headwayData = useMemo(() => {
    if (!trafficData) return []
    
    const totalVehicles = selectedLanes.includes('all') 
      ? trafficData.total_vehicles 
      : Object.entries(trafficData.lane_metrics)
          .filter(([laneId]) => selectedLanes.includes(`lane${laneId}`))
          .reduce((sum, [, metrics]) => sum + metrics.count, 0)
    
    return [
      { interval: "0-2s", count: Math.round(totalVehicles * 0.15) },
      { interval: "2-4s", count: Math.round(totalVehicles * 0.25) },
      { interval: "4-6s", count: Math.round(totalVehicles * 0.30) },
      { interval: "6-8s", count: Math.round(totalVehicles * 0.20) },
      { interval: "8-10s", count: Math.round(totalVehicles * 0.08) },
      { interval: "10s+", count: Math.round(totalVehicles * 0.02) },
    ]
  }, [trafficData, selectedLanes])

  // Function to generate vehicle breakdown for a specific cell
  const generateVehicleBreakdown = (
    timeSlot: string,
    lane: string,
    direction: string,
    totalCount: number,
  ): VehicleBreakdown => {
    // If direction is "Raw" or "All Directions", use actual vehicle type data from the API
    if ((direction === "Raw" || direction === "All Directions") && trafficData?.lane_metrics) {
      const laneNumber = lane.replace("Lane ", "")
      const laneMetrics = trafficData.lane_metrics[laneNumber]
      
      if (laneMetrics?.vehicle_types) {
        // Color mapping for different vehicle types
        const colorMap: Record<string, string> = {
          'Sedan': '#3b82f6',
          'SUV / Hatchback': '#ef4444', 
          'Truck / Tractor': '#10b981',
          'Bus': '#f59e0b',
          'Van': '#8b5cf6',
          'Pickup': '#06b6d4',
          'Jeep': '#f97316',
          'Bike': '#84cc16',
        };

        const breakdown = Object.entries(laneMetrics.vehicle_types).map(([type, count]) => ({
          name: type,
          count: count,
          percentage: totalCount > 0 ? Math.round((count / totalCount) * 100) : 0,
          color: colorMap[type] || '#6b7280', // Default gray for unknown types
        }));

        return {
          timeSlot,
          lane,
          direction,
          totalCount,
          breakdown,
        };
      }
    }

    // For non-Raw directions or when no API data is available, use simulated data
    const carCount = Math.round(totalCount * 0.70)
    const truckCount = Math.round(totalCount * 0.15)
    const motorcycleCount = Math.round(totalCount * 0.10)
    const busCount = totalCount - carCount - truckCount - motorcycleCount

    return {
      timeSlot,
      lane,
      direction,
      totalCount,
      breakdown: [
        {
          name: "Cars",
          count: carCount,
          percentage: Math.round((carCount / totalCount) * 100),
          color: "#3b82f6",
        },
        {
          name: "Trucks",
          count: truckCount,
          percentage: Math.round((truckCount / totalCount) * 100),
          color: "#ef4444",
        },
        {
          name: "Motorcycles",
          count: motorcycleCount,
          percentage: Math.round((motorcycleCount / totalCount) * 100),
          color: "#10b981",
        },
        {
          name: "Buses",
          count: busCount,
          percentage: Math.round((busCount / totalCount) * 100),
          color: "#f59e0b",
        },
      ],
    }
  }

  // Handle cell click to show breakdown
  const handleCellClick = (timeSlot: string, lane: string, direction: string, count: number) => {
    if (count > 0) {
      const breakdown = generateVehicleBreakdown(timeSlot, lane, direction, count)
      setSelectedBreakdown(breakdown)
      setShowBreakdownModal(true)
    }
  }

  return (
    <div className="min-h-screen bg-gradient-to-br from-slate-50 to-slate-100 p-4">
      <div className="max-w-7xl mx-auto space-y-6">
        {/* Header */}
        <div className="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-4 bg-white rounded-lg p-6 shadow-sm border">
          <div>
            <h1 className="text-3xl font-bold text-gray-900">Smart Camera Dashboard</h1>
            <p className="text-gray-600 mt-1">Real-time traffic monitoring and analytics</p>
          </div>

          <div className="flex flex-col sm:flex-row gap-3">
            <div className="flex items-center gap-2">
              <MapPin className="h-4 w-4 text-gray-500" />
              <Select value={selectedLocation} onValueChange={setSelectedLocation}>
                <SelectTrigger className="w-48">
                  <SelectValue placeholder="Select location" />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="intersection-1">Main St & 1st Ave</SelectItem>
                  <SelectItem value="intersection-2">Broadway & 5th St</SelectItem>
                  <SelectItem value="highway-101">Highway 101 - Mile 15</SelectItem>
                  <SelectItem value="downtown">Downtown District</SelectItem>
                </SelectContent>
              </Select>
            </div>

            <div className="flex items-center gap-2">
              <CalendarDays className="h-4 w-4 text-gray-500" />
              <Select value={selectedPeriod} onValueChange={setSelectedPeriod}>
                <SelectTrigger className="w-32">
                  <SelectValue placeholder="Time period" />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="15m">15 minutes</SelectItem>
                  <SelectItem value="1h">1 hour</SelectItem>
                  <SelectItem value="6h">6 hours</SelectItem>
                  <SelectItem value="24h">24 hours</SelectItem>
                  <SelectItem value="7d">7days</SelectItem>
                </SelectContent>
              </Select>
            </div>

            <div className="flex items-center gap-2">
              <Layers className="h-4 w-4 text-gray-500" />
              <div className="relative">
                <Button
                  variant="outline"
                  className="w-32 justify-between bg-transparent"
                  onClick={() => setShowLanesDropdown(!showLanesDropdown)}
                >
                  {selectedLanes.includes("all") ? "All Lanes" : `${selectedLanes.length} Lane(s)`}
                  <ChevronDown className="h-4 w-4" />
                </Button>
                {showLanesDropdown && (
                  <div className="absolute top-full left-0 mt-1 w-48 bg-white border rounded-md shadow-lg z-50">
                    <div className="p-2 space-y-2">
                      <label className="flex items-center space-x-2 cursor-pointer">
                        <input
                          type="checkbox"
                          checked={selectedLanes.includes("all")}
                          onChange={(e) => {
                            if (e.target.checked) {
                              setSelectedLanes(["all"])
                            } else {
                              setSelectedLanes([])
                            }
                          }}
                          className="rounded"
                        />
                        <span className="font-medium">All Lanes</span>
                      </label>
                      <hr />
                      {availableLanes.slice(1).map((lane) => (
                        <label key={lane.id} className="flex items-center space-x-2 cursor-pointer">
                          <input
                            type="checkbox"
                            checked={selectedLanes.includes(lane.id) || selectedLanes.includes("all")}
                            disabled={selectedLanes.includes("all")}
                            onChange={(e) => {
                              if (e.target.checked) {
                                setSelectedLanes([...selectedLanes.filter((l) => l !== "all"), lane.id])
                              } else {
                                setSelectedLanes(selectedLanes.filter((l) => l !== lane.id && l !== "all"))
                              }
                            }}
                            className="rounded"
                          />
                          <span>{lane.name}</span>
                        </label>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            </div>

            <div className="flex gap-2">
              <Button variant="outline" size="sm" onClick={handleRefresh} disabled={isRefreshing}>
                <RefreshCw className={`h-4 w-4 mr-2 ${isRefreshing ? "animate-spin" : ""}`} />
                Refresh
              </Button>
              <Button variant="outline" size="sm">
                <Download className="h-4 w-4 mr-2" />
                Export
              </Button>
            </div>
          </div>
        </div>

        {/* Status Bar */}
        <div className="flex flex-wrap gap-2">
          <Badge variant="secondary" className="bg-blue-100 text-blue-800">
            Last updated: {lastUpdated ? lastUpdated.toLocaleTimeString() : 'Never'}
          </Badge>
          {error && (
            <Badge variant="destructive" className="bg-red-100 text-red-800">
              Error: {error}
            </Badge>
          )}
        </div>

        {/* KPI Cards */}
        <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-5 xl:grid-cols-5 gap-4">
          <Card>
            <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
              <CardTitle className="text-sm font-medium">Total Vehicle Count</CardTitle>
              <Car className="h-4 w-4 text-muted-foreground" />
            </CardHeader>
            <CardContent>
              <div className="text-2xl font-bold">
                {loading ? '...' : chartData.totalVehicles.toLocaleString()}
              </div>
              <p className="text-xs text-muted-foreground">
                {selectedLanes.includes('all') ? 'All lanes (15 min)' : 'Selected lanes (15 min)'}
              </p>
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
              <CardTitle className="text-sm font-medium">
                {selectedLanes.includes('all') ? 'Total Flow Rate' : 'Avg Flow Rate'}
              </CardTitle>
              <TrendingUp className="h-4 w-4 text-muted-foreground" />
            </CardHeader>
            <CardContent>
              <div className="text-2xl font-bold">
                {loading ? '...' : `${chartData.totalFlowRate} veh/hr`}
              </div>
              <p className="text-xs text-muted-foreground">
                {selectedLanes.includes('all') ? 'Total across all lanes' : 'Average across selected lanes'}
              </p>
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
              <CardTitle className="text-sm font-medium">Avg Speed</CardTitle>
              <Activity className="h-4 w-4 text-muted-foreground" />
            </CardHeader>
            <CardContent>
              <div className="text-2xl font-bold">
                {loading ? '...' : `${chartData.avgSpeed} km/h`}
              </div>
              <p className="text-xs text-muted-foreground">Average across selected lanes</p>
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
              <CardTitle className="text-sm font-medium">Occupancy Rate</CardTitle>
              <Clock className="h-4 w-4 text-muted-foreground" />
            </CardHeader>
            <CardContent>
              <div className="text-2xl font-bold">
                {loading ? '...' : `${chartData.occupancyRate}%`}
              </div>
              <p className="text-xs text-muted-foreground">Average across selected lanes</p>
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
              <CardTitle className="text-sm font-medium">Vehicle Density</CardTitle>
              <Layers className="h-4 w-4 text-muted-foreground" />
            </CardHeader>
            <CardContent>
              <div className="text-2xl font-bold">
                {loading ? '...' : `${chartData.vehicleDensity} veh/km`}
              </div>
              <p className="text-xs text-muted-foreground">Average across selected lanes</p>
            </CardContent>
          </Card>
        </div>

        {/* Charts Row */}
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6 mb-6">
          {/* Vehicle Count by Type */}
          <Card>
            <CardHeader>
              <CardTitle>Vehicle Count by Type</CardTitle>
              <CardDescription>Distribution of vehicle categories (Total: {chartData.totalVehicles})</CardDescription>
            </CardHeader>
            <CardContent>
              {loading ? (
                <div className="h-[300px] flex items-center justify-center">
                  <RefreshCw className="h-6 w-6 animate-spin" />
                  <span className="ml-2">Loading...</span>
                </div>
              ) : error ? (
                <div className="h-[300px] flex items-center justify-center text-red-500">
                  <span>Error: {error}</span>
                </div>
              ) : (
                <ChartContainer
                  config={{
                    vehicles: { label: "Vehicles", color: "#8884d8" },
                  }}
                  className="h-[300px] w-full"
                >
                  <ResponsiveContainer width="100%" height="100%">
                    <PieChart>
                      <Pie
                        data={chartData.vehicleTypeData}
                        cx="50%"
                        cy="50%"
                        labelLine={false}
                        label={({ name, percent, count }) => `${name}: ${count} (${((percent || 0) * 100).toFixed(0)}%)`}
                        outerRadius={70}
                        fill="#8884d8"
                        dataKey="value"
                      >
                        {chartData.vehicleTypeData.map((entry, index) => (
                          <Cell key={`cell-${index}`} fill={entry.color} />
                        ))}
                    </Pie>
                    <ChartTooltip
                      content={<ChartTooltipContent />}
                        formatter={(value, name, props) => [
                          `${props.payload.count} vehicles (${value}%)`,
                          props.payload.name,
                        ]}
                    />
                  </PieChart>
                </ResponsiveContainer>
              </ChartContainer>
              )}
            </CardContent>
          </Card>

          {/* Headway & Gap Analysis */}
          <Card>
            <CardHeader className="flex flex-row items-center justify-between">
              <div>
              <CardTitle>Headway & Gap Analysis</CardTitle>
              <CardDescription>Time intervals between vehicles</CardDescription>
              </div>
              <div className="flex items-center space-x-4 text-sm">
                <div className="flex items-center">
                  <div className="w-3 h-3 bg-blue-500 rounded mr-1"></div>
                  <span>{chartData.avgHeadway.toFixed(1)}s</span>
                  <span className="ml-1 text-gray-600">Avg Headway</span>
                </div>
                <div className="flex items-center">
                  <div className="w-3 h-3 bg-green-500 rounded mr-1"></div>
                  <span>{chartData.avgGap.toFixed(1)}s</span>
                  <span className="ml-1 text-gray-600">Avg Gap</span>
                </div>
              </div>
            </CardHeader>
            <CardContent>
              {loading ? (
                <div className="h-[200px] flex items-center justify-center">
                  <RefreshCw className="h-6 w-6 animate-spin" />
                  <span className="ml-2">Loading...</span>
                </div>
              ) : error ? (
                <div className="h-[200px] flex items-center justify-center text-red-500">
                  <span>Error: {error}</span>
                </div>
              ) : (
                <div className="h-[200px]">
                  <ChartContainer
                    config={{
                      count: { label: "Count", color: "#3b82f6" },
                    }}
                    className="h-full w-full"
                  >
                    <ResponsiveContainer width="100%" height="100%">
                      <BarChart data={headwayData}>
                        <XAxis dataKey="interval" />
                        <YAxis hide />
                        <ChartTooltip content={<ChartTooltipContent />} />
                        <Bar dataKey="count" fill="#3b82f6" radius={[2, 2, 0, 0]} />
                      </BarChart>
                    </ResponsiveContainer>
                  </ChartContainer>
                </div>
              )}
            </CardContent>
          </Card>
        </div>

        {/* Second Row of Charts */}
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6 mb-6">
          {/* Road Occupancy */}
          <Card>
            <CardHeader className="flex flex-row items-center justify-between">
              <div>
                <CardTitle>Road Occupancy</CardTitle>
                <CardDescription>Percentage of road occupied by vehicles</CardDescription>
              </div>
              <Select defaultValue="15min">
                <SelectTrigger className="w-20">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="15min">15 min</SelectItem>
                  <SelectItem value="1h">1 hour</SelectItem>
                  <SelectItem value="6h">6 hours</SelectItem>
                  <SelectItem value="24h">24 hours</SelectItem>
                </SelectContent>
              </Select>
            </CardHeader>
            <CardContent>
              {loading ? (
                <div className="h-[180px] flex items-center justify-center">
                  <RefreshCw className="h-6 w-6 animate-spin" />
                  <span className="ml-2">Loading...</span>
                </div>
              ) : error ? (
                <div className="h-[180px] flex items-center justify-center text-red-500">
                  <span>Error: {error}</span>
                </div>
              ) : (
                <div className="flex flex-col items-center space-y-4">
                  <div className="relative w-32 h-32">
                    <svg className="w-32 h-32 transform -rotate-90" viewBox="0 0 36 36">
                      <path
                        d="M18 2.0845 a 15.9155 15.9155 0 0 1 0 31.831 a 15.9155 15.9155 0 0 1 0 -31.831"
                        fill="none"
                        stroke="#e5e7eb"
                        strokeWidth="3"
                      />
                      <path
                        d="M18 2.0845 a 15.9155 15.9155 0 0 1 0 31.831 a 15.9155 15.9155 0 0 1 0 -31.831"
                        fill="none"
                        stroke="#3b82f6"
                        strokeWidth="3"
                        strokeDasharray={`${chartData.roadOccupancy}, 100`}
                        strokeLinecap="round"
                      />
                    </svg>
                    <div className="absolute inset-0 flex items-center justify-center">
                      <span className="text-3xl font-bold">{chartData.roadOccupancy}%</span>
                    </div>
                  </div>
                  <div className={`px-3 py-1 rounded-full text-sm text-white ${
                    chartData.roadOccupancy < 30 ? 'bg-green-500' : 
                    chartData.roadOccupancy < 70 ? 'bg-yellow-500' : 'bg-red-500'
                  }`}>
                    {chartData.roadOccupancy < 30 ? 'Low Occupancy' : 
                     chartData.roadOccupancy < 70 ? 'Moderate Occupancy' : 'High Occupancy'}
                  </div>
                </div>
              )}
            </CardContent>
          </Card>

          {/* Vehicle Length Analysis */}
          <Card>
            <CardHeader>
              <CardTitle>Vehicle Length Analysis</CardTitle>
              <CardDescription>Distribution of vehicle lengths</CardDescription>
            </CardHeader>
            <CardContent>
              {loading ? (
                <div className="h-[180px] flex items-center justify-center">
                  <RefreshCw className="h-6 w-6 animate-spin" />
                  <span className="ml-2">Loading...</span>
                </div>
              ) : error ? (
                <div className="h-[180px] flex items-center justify-center text-red-500">
                  <span>Error: {error}</span>
                </div>
              ) : (
                <div className="space-y-4">
                  <div className="text-center">
                    <div className="text-3xl font-bold text-gray-900">
                      {chartData.avgVehicleLength.toFixed(1)}m
                    </div>
                    <div className="text-sm text-gray-600">Average Length</div>
                  </div>

                  <ChartContainer
                    config={{
                      count: { label: "Count", color: "#8b5cf6" },
                    }}
                    className="h-[120px] w-full"
                  >
                    <ResponsiveContainer width="100%" height="100%">
                      <BarChart data={chartData.vehicleLengthData} margin={{ top: 5, right: 5, bottom: 5, left: 5 }}>
                        <XAxis dataKey="range" fontSize={10} />
                        <YAxis hide />
                        <ChartTooltip
                          content={<ChartTooltipContent />}
                          formatter={(value, name) => [
                            `${value} vehicles (${chartData.vehicleLengthData.find((d) => d.count === value)?.percentage}%)`,
                            "Count",
                          ]}
                        />
                        <Bar dataKey="count" fill="#8b5cf6" radius={[2, 2, 0, 0]} />
                      </BarChart>
                    </ResponsiveContainer>
                  </ChartContainer>

                  <div className="flex justify-between items-center text-xs">
                    <div className="text-center">
                      <div className="font-semibold text-blue-600">
                        {trafficData ? 
                          Object.values(trafficData.lane_metrics)
                            .filter((_, index) => selectedLanes.includes('all') || selectedLanes.includes(`lane${index + 1}`))
                            .reduce((min, metrics) => Math.min(min, metrics.vehicle_length_analysis.minimum), Infinity)
                            .toFixed(1) + 'm' 
                          : '0m'}
                      </div>
                      <div className="text-gray-600">Min</div>
                    </div>
                    <div className="text-center">
                      <div className="font-semibold text-red-600">
                        {trafficData ? 
                          Object.values(trafficData.lane_metrics)
                            .filter((_, index) => selectedLanes.includes('all') || selectedLanes.includes(`lane${index + 1}`))
                            .reduce((max, metrics) => Math.max(max, metrics.vehicle_length_analysis.maximum), 0)
                            .toFixed(1) + 'm' 
                          : '0m'}
                      </div>
                      <div className="text-gray-600">Max</div>
                    </div>
                  </div>
                </div>
              )}
            </CardContent>
          </Card>
        </div>

        {/* Turn Counts Section */}
        <Card>
          <CardHeader>
            <div className="flex items-center justify-between">
              <div>
                <CardTitle>Turn Counts by Lane</CardTitle>
                <CardDescription>Traffic flow analysis by direction</CardDescription>
              </div>
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setIsTurnCountsExpanded(!isTurnCountsExpanded)}
                className="text-gray-600 hover:text-gray-900"
              >
                {isTurnCountsExpanded ? (
                  <>
                    <ChevronUp className="h-4 w-4 mr-2" />
                    Collapse
                  </>
                ) : (
                  <>
                    <ChevronDown className="h-4 w-4 mr-2" />
                    View Details
                  </>
                )}
              </Button>
            </div>
          </CardHeader>
            <CardContent>
            {/* Summary Row */}
            <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mb-6">
              {turnCountsData.map((turnData) => (
                <div key={turnData.id} className="text-center p-4 bg-gray-50 rounded-lg border">
                  <div className="text-sm font-medium text-gray-600">{turnData.primaryLane}</div>
                  <div className="text-2xl font-bold text-gray-900 mt-1">
                    {turnData.totalCount}
                </div>
                  <div className="text-xs text-gray-500">{turnData.percentage}% of total</div>
                  <div className="text-xs text-blue-600 mt-1">{turnData.direction}</div>
                </div>
              ))}
              </div>

            {/* Detailed Table */}
            {isTurnCountsExpanded && (
              <div className="space-y-4">
                <div className="border rounded-lg overflow-hidden">
                  <table className="w-full">
                    <thead className="bg-gray-50">
                      <tr>
                        <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
                          Lane
                      </th>
                        <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
                          Direction
                      </th>
                        <th className="px-4 py-3 text-right text-xs font-medium text-gray-500 uppercase tracking-wider">
                          Count
                      </th>
                        <th className="px-4 py-3 text-right text-xs font-medium text-gray-500 uppercase tracking-wider">
                          Percentage
                      </th>
                        <th className="px-4 py-3 text-center text-xs font-medium text-gray-500 uppercase tracking-wider">
                          Vehicle Breakdown
                      </th>
                    </tr>
                  </thead>
                    <tbody className="bg-white divide-y divide-gray-200">
                      {turnCountsData.map((turnData) => (
                        <tr key={turnData.id} className="hover:bg-gray-50">
                          <td className="px-4 py-4 whitespace-nowrap text-sm font-medium text-gray-900">
                            {turnData.primaryLane}
                            </td>
                          <td className="px-4 py-4 whitespace-nowrap text-sm text-gray-500">
                            {turnData.direction}
                            </td>
                          <td className="px-4 py-4 whitespace-nowrap text-sm text-gray-900 text-right">
                            {turnData.totalCount.toLocaleString()}
                            </td>
                          <td className="px-4 py-4 whitespace-nowrap text-sm text-gray-500 text-right">
                            {turnData.percentage}%
                            </td>
                          <td className="px-4 py-4 whitespace-nowrap text-center">
                            <Button
                              variant="outline"
                              size="sm"
                              onClick={() => handleCellClick(
                                new Date().toLocaleTimeString(),
                                turnData.primaryLane,
                                turnData.direction,
                                turnData.totalCount
                              )}
                              className="text-xs"
                            >
                              View Details
                            </Button>
                            </td>
                          </tr>
                      ))}
                  </tbody>
                </table>
              </div>

              {/* Summary Statistics */}
              <div className="mt-6 grid grid-cols-1 md:grid-cols-4 gap-4">
                <div className="bg-blue-50 p-4 rounded-lg border">
                  <div className="text-sm font-medium text-blue-800">Lane 1 Total</div>
                  <div className="text-2xl font-bold text-blue-900">
                    {trafficData?.lane_metrics?.['1']?.count?.toLocaleString() || '0'}
                  </div>
                  <div className="text-xs text-blue-600">Latest count from current session</div>
                </div>
                <div className="bg-green-50 p-4 rounded-lg border">
                  <div className="text-sm font-medium text-green-800">Lane 2 Total</div>
                  <div className="text-2xl font-bold text-green-900">
                    {trafficData?.lane_metrics?.['2']?.count?.toLocaleString() || '0'}
                  </div>
                  <div className="text-xs text-green-600">Latest count from current session</div>
                </div>
                <div className="bg-yellow-50 p-4 rounded-lg border">
                  <div className="text-sm font-medium text-yellow-800">Lane 3 Total</div>
                  <div className="text-2xl font-bold text-yellow-900">
                    {trafficData?.lane_metrics?.['3']?.count?.toLocaleString() || '0'}
                  </div>
                  <div className="text-xs text-yellow-600">Latest count from current session</div>
                </div>
                <div className="bg-purple-50 p-4 rounded-lg border">
                  <div className="text-sm font-medium text-purple-800">Lane 4 Total</div>
                  <div className="text-2xl font-bold text-purple-900">
                    {trafficData?.lane_metrics?.['4']?.count?.toLocaleString() || '0'}
                  </div>
                  <div className="text-xs text-purple-600">Latest count from current session</div>
                </div>
              </div>
              </div>
          )}
          </CardContent>
        </Card>

        {/* Vehicle Type Breakdown Modal */}
        {showBreakdownModal && selectedBreakdown && (
          <div className="fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center z-50 p-4">
            <div className="bg-white rounded-lg shadow-xl max-w-2xl w-full max-h-[90vh] overflow-auto">
              <div className="flex items-center justify-between p-6 border-b">
                <div>
                  <h3 className="text-lg font-semibold text-gray-900">Vehicle Type Breakdown</h3>
                  <p className="text-sm text-gray-600">
                    {selectedBreakdown.lane} - {selectedBreakdown.direction} | {selectedBreakdown.timeSlot}
                  </p>
                </div>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => setShowBreakdownModal(false)}
                  className="text-gray-400 hover:text-gray-600"
                >
                  <X className="h-5 w-5" />
                </Button>
              </div>

              <div className="p-6">
                {/* Total Count */}
                <div className="text-center mb-6">
                  <div className="text-3xl font-bold text-gray-900">{selectedBreakdown.totalCount}</div>
                  <div className="text-sm text-gray-600">Total Vehicles</div>
                </div>

                {/* Pie Chart */}
                <div className="mb-6">
                  <ChartContainer
                    config={{
                      cars: { label: "Cars", color: "#3b82f6" },
                      trucks: { label: "Trucks", color: "#ef4444" },
                      motorcycles: { label: "Motorcycles", color: "#10b981" },
                      buses: { label: "Buses", color: "#f59e0b" },
                    }}
                    className="h-[300px] w-full"
                  >
                    <ResponsiveContainer width="100%" height="100%">
                      <PieChart>
                        <Pie
                          data={selectedBreakdown.breakdown}
                          cx="50%"
                          cy="50%"
                          labelLine={false}
                          label={({ name, percentage }) => `${name}: ${percentage}%`}
                          outerRadius={100}
                          fill="#8884d8"
                          dataKey="count"
                        >
                          {selectedBreakdown.breakdown.map((entry, index) => (
                            <Cell key={`cell-${index}`} fill={entry.color} />
                          ))}
                        </Pie>
                        <ChartTooltip
                          content={<ChartTooltipContent />}
                          formatter={(value, name, props) => [
                            `${value} vehicles (${props.payload.percentage}%)`,
                            props.payload.name,
                          ]}
                        />
                      </PieChart>
                    </ResponsiveContainer>
                  </ChartContainer>
                </div>

                {/* Breakdown Table */}
                <div className="space-y-3">
                  <h4 className="font-medium text-gray-900">Detailed Breakdown</h4>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    {selectedBreakdown.breakdown.map((item, index) => (
                      <div key={index} className="flex items-center justify-between p-3 bg-gray-50 rounded-lg">
                        <div className="flex items-center gap-3">
                          <div className="w-4 h-4 rounded-full" style={{ backgroundColor: item.color }}></div>
                          <span className="font-medium text-gray-900">{item.name}</span>
                        </div>
                        <div className="text-right">
                          <div className="font-bold text-gray-900">{item.count}</div>
                          <div className="text-xs text-gray-600">{item.percentage}%</div>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>

                {/* Export Button */}
                <div className="mt-6 flex justify-end">
                  <Button variant="outline" size="sm">
                    <Download className="h-4 w-4 mr-2" />
                    Export Breakdown
                  </Button>
                </div>
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
