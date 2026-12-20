import type { ReactElement } from "react";
import { Navigate, Route, Routes, useParams } from "react-router-dom";
import { RequireAuth } from "./auth";
import Board from "./screens/Board";
import Exam from "./screens/Exam";
import FollowUps from "./screens/FollowUps";
import FindChild from "./screens/FindChild";
import MotherMode from "./screens/MotherMode";
import NewChild from "./screens/NewChild";
import Result from "./screens/Result";
import Review from "./screens/Review";
import SignIn from "./screens/SignIn";
import Slip from "./screens/Slip";
import Talk from "./screens/Talk";

/** Every route of the app. Visit screens follow the visit: talk -> exam -> review -> result -> mother/slip. */
export const PATHS = {
  signIn: "/",
  find: "/find",
  followUps: "/follow-ups",
  newChild: "/children/new",
  talk: (id: string) => `/visits/${id}/talk`,
  exam: (id: string, step?: string) => `/visits/${id}/exam${step ? `/${step}` : ""}`,
  review: (id: string) => `/visits/${id}/review`,
  result: (id: string) => `/visits/${id}/result`,
  mother: (id: string) => `/visits/${id}/mother`,
  slip: (id: string) => `/visits/${id}/slip`,
  board: "/board",
};

/** The old Speak screen is gone: old links land on Talk to Didi. */
function SpeakRedirect() {
  const { visitId = "" } = useParams();
  return <Navigate to={PATHS.talk(visitId)} replace />;
}

const auth = (el: ReactElement, role?: "MO") => <RequireAuth role={role}>{el}</RequireAuth>;

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<SignIn />} />
      <Route path="/follow-ups" element={auth(<FollowUps />)} />
      <Route path="/find" element={auth(<FindChild />)} />
      <Route path="/children/new" element={auth(<NewChild />)} />
      <Route path="/visits/:visitId/talk" element={auth(<Talk />)} />
      <Route path="/visits/:visitId/speak" element={<SpeakRedirect />} />
      <Route path="/visits/:visitId/exam" element={auth(<Exam />)} />
      <Route path="/visits/:visitId/exam/:step" element={auth(<Exam />)} />
      <Route path="/visits/:visitId/review" element={auth(<Review />)} />
      <Route path="/visits/:visitId/result" element={auth(<Result />)} />
      <Route path="/visits/:visitId/mother" element={auth(<MotherMode />)} />
      <Route path="/visits/:visitId/slip" element={auth(<Slip />)} />
      <Route path="/board" element={auth(<Board />, "MO")} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
