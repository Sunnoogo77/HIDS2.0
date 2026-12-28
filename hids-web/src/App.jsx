import { Navigate, Route, Routes } from "react-router-dom";
import Shell from "./components/Shell";
import { Loading } from "./components/ui";
import { useSession } from "./context/session";
import { DataProvider } from "./context/DataProvider";
import Item from "./pages/Item";
import Journal from "./pages/Journal";
import Learn from "./pages/Learn";
import Login from "./pages/Login";
import Machines from "./pages/Machines";
import Network from "./pages/Network";
import Overview from "./pages/Overview";
import Report from "./pages/Report";
import Settings from "./pages/Settings";
import Watch from "./pages/Watch";

export default function App() {
  const { user, ready } = useSession();
  if (!ready) return <Loading />;
  if (!user) return <Login />;
  return (
    <DataProvider>
      <Shell>
        <Routes>
          <Route path="/" element={<Overview />} />
          <Route path="/surveillance" element={<Watch />} />
          <Route path="/surveillance/:plural/:id" element={<Item />} />
          <Route path="/journal" element={<Journal />} />
          <Route path="/machines" element={<Machines />} />
          <Route path="/connexions" element={<Network />} />
          <Route path="/apprendre" element={<Learn />} />
          <Route path="/rapport" element={<Report />} />
          <Route path="/reglages" element={<Settings />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </Shell>
    </DataProvider>
  );
}
